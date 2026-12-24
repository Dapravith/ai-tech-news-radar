import io
import os
from pathlib import Path
from textwrap import dedent
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from src.api.media import telegram


class DeliverySafetyTests(TestCase):
    def test_server_error_is_uncertain_for_both_send_methods(self):
        for method in ("sendPhoto", "sendMessage"):
            error = HTTPError("offline", 502, "Bad gateway", {}, None)
            with patch("src.api.media.urlopen", side_effect=error):
                with self.assertRaisesRegex(RuntimeError, method + " unavailable"):
                    telegram("offline", method)

    def test_invalid_acknowledgement_is_uncertain(self):
        for body in (b'{"ok":"false","result":{}}', b'{"ok":true}', b'null'):
            with patch("src.api.media.urlopen", return_value=io.BytesIO(body)):
                with self.assertRaisesRegex(RuntimeError, "sendMessage unavailable"):
                    telegram("offline", "sendMessage")

    def test_alert_rejects_non_private_targets_and_invalid_success(self):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/private-failure.yml"
        script = dedent(workflow.read_text().split("run: |", 1)[1])
        with patch.dict(os.environ, TOKEN="offline", MESSAGE="test", GITHUB_REPOSITORY="test",
                        GITHUB_RUN_ID="1"), patch("urllib.request.urlopen") as send:
            for chat in ("@public", "-1001234", "0", "123x"):
                os.environ["CHAT"] = chat
                with self.assertRaises(SystemExit):
                    exec(script, {})
            send.assert_not_called()
            os.environ["CHAT"] = "123"
            send.return_value = io.BytesIO(b'{"ok":"false"}')
            with self.assertRaises(SystemExit):
                exec(script, {})
            send.return_value = io.BytesIO(b'{"ok":true}')
            exec(script, {})

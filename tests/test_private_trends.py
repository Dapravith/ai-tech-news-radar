import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import private_trends as agent


class PrivateAgentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "seen.json"
        self.enterContext(patch.dict(os.environ, dict(TELEGRAM_BOT_TOKEN="test",
                                                     TELEGRAM_CHAT_ID="123",
                                                     OPENROUTER_API_KEY="")))
        self.now = datetime(2026, 12, 22, 6, tzinfo=timezone.utc)
        self.clock = self.enterContext(patch.object(agent, "utc_now", return_value=self.now))
        self.row = dict(title="Government announces <policy> & agreement", category="World",
                        source="BBC World", url="https://example.org/story", summary="RSS excerpt",
                        published=self.now)
        self.feed = self.enterContext(patch.object(agent, "collect", return_value=([self.row], False)))
        self.send = self.enterContext(patch.object(agent, "send_telegram"))

    def test_preview(self):
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            agent.run(self.path)
            self.assertIn("&lt;policy&gt; &amp;", output.getvalue())
        self.send.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_private_once(self):
        agent.run(self.path, True)
        self.assertEqual(self.send.call_args.args[2], "123")
        self.assertNotIn("example.org", self.path.read_text())
        agent.run(self.path, True)
        self.feed.assert_called_once()
        self.clock.return_value += timedelta(hours=1)
        agent.run(self.path, True)
        self.row["url"] += "/syndicated"
        agent.run(self.path, True)
        self.send.assert_called_once()

    def test_rejected_delivery(self):
        self.send.side_effect = RuntimeError
        with self.assertRaises(RuntimeError):
            agent.run(self.path, True)
        self.assertFalse(self.path.exists())

    def test_no_channels(self):
        for chat in ("-100123", "@channel", ""):
            os.environ["TELEGRAM_CHAT_ID"] = chat
            with self.assertRaises(ValueError):
                agent.run(self.path, True)
        self.send.assert_not_called()

    def test_age_and_publisher(self):
        for hours in (-4, 1):
            self.row["published"] = self.now + timedelta(hours=hours)
            agent.run(self.path, True)
        self.row.update(source="Google News World", published=self.now)
        agent.run(self.path, True)
        self.send.assert_not_called()

    def test_ai_choices(self):
        os.environ["OPENROUTER_API_KEY"] = "test"
        rows = [dict(self.row, id="abc", rank=50)]
        for ids, expected in [([], []), (["abc", "abc"], rows), (["unknown"], [])]:
            content = json.dumps(dict(items=[dict(id=i) for i in ids]))
            response = dict(choices=[dict(message=dict(content=content))])
            with patch.object(agent, "urlopen", return_value=io.StringIO(json.dumps(response))):
                self.assertEqual(agent.edit(rows), expected)

    def test_ai_outage(self):
        os.environ["OPENROUTER_API_KEY"] = "test"
        with patch.object(agent, "urlopen", side_effect=TimeoutError):
            agent.run(self.path, True)
        self.send.assert_called_once()

    def test_fallback_diversity(self):
        rows = [dict(self.row, rank=65, id=i) for i in range(4)]
        rows[-1]["category"] = "Science"
        self.assertEqual([row["id"] for row in agent.edit(rows)], [0, 3, 1])

import http.client
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from src.harness import __main__ as harness
from src.harness import trace
from src.models import openrouter

REPLY = {"choices": [{"message": {"content": '{"items": []}'}}],
         "usage": {"prompt_tokens": 120, "completion_tokens": 30}}


def reply():
    return io.BytesIO(json.dumps(REPLY).encode())


def call_model():
    return openrouter.complete("secret draft", "user", key="offline", model="test/model", max_tokens=10)


class HarnessTest(unittest.TestCase):
    def setUp(self):
        self.runs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(harness, "RUNS", self.runs))
        self.enterContext(patch.object(sys, "argv", list(sys.argv)))

    def run_agent(self, main, args=()):
        module = types.ModuleType("fake_agent")
        module.main = main
        self.enterContext(patch.dict(sys.modules, {"fake_agent": module}))
        self.enterContext(patch.dict(harness.AGENTS, {"fake": "fake_agent"}))
        code = harness.run("fake", list(args))
        return code, json.loads((self.runs / "fake.json").read_text())

    def test_repository_passes_preflight(self):
        self.assertEqual(harness.check(), [])

    def test_run_records_model_usage_without_prompt_text(self):
        def main():
            self.assertEqual(sys.argv[1:], ["--dry-run"])
            call_model()
            return 0

        with patch("src.models.openrouter.urlopen", return_value=reply()):
            code, record = self.run_agent(main, ["--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(record["model_calls"][0]["prompt_tokens"], 120)
        self.assertNotIn("secret draft", json.dumps(record))

    def test_crashes_and_exit_messages_fail_the_run(self):
        def crash():
            raise RuntimeError("offline")

        def refuse():
            raise SystemExit("Use a separate RADAR_BOT_TOKEN")

        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.run_agent(crash)[1]["error"], "RuntimeError")
        with patch("sys.stderr", io.StringIO()):
            code, record = self.run_agent(refuse)
        self.assertEqual((code, record["error"]), (1, "SystemExit"))

    def test_model_calls_outside_a_run_are_ignored(self):
        with patch("src.models.openrouter.urlopen", return_value=reply()):
            call_model()
        self.assertEqual(trace.stop()["model_calls"], [])


class ModelRetryTest(unittest.TestCase):
    def setUp(self):
        self.sleep = self.enterContext(patch.object(openrouter.time, "sleep"))

    def test_gateway_errors_are_retried(self):
        busy = HTTPError("offline", 503, "Busy", {}, None)
        with patch("src.models.openrouter.urlopen", side_effect=[busy, reply()]) as http:
            self.assertEqual(call_model(), [])
        self.assertEqual(http.call_count, 2)

    def test_payment_required_stops_after_one_request(self):
        error = HTTPError('offline', 402, 'Payment required', {}, None)
        with patch('src.models.openrouter.urlopen', side_effect=error) as http:
            with self.assertRaises(HTTPError) as raised:
                call_model()
        self.assertEqual(raised.exception.code, 402)
        http.assert_called_once()
        self.sleep.assert_not_called()

    def test_client_errors_and_timeouts_are_not_retried(self):
        for error in (HTTPError("offline", 400, "Bad request", {}, None),
                      URLError(TimeoutError("timed out")), TimeoutError()):
            with patch("src.models.openrouter.urlopen", side_effect=error) as http:
                with self.assertRaises(type(error)):
                    call_model()
            self.assertEqual(http.call_count, 1)
        self.sleep.assert_not_called()

    def test_gives_up_after_three_attempts(self):
        down = URLError(ConnectionResetError())
        with patch("src.models.openrouter.urlopen", side_effect=[down, down, down]) as http:
            with self.assertRaises(URLError):
                call_model()
        self.assertEqual(http.call_count, 3)

    def test_dropped_connection_is_retried_and_parse_error_is_traced(self):
        dropped = http.client.RemoteDisconnected("closed")
        with patch("src.models.openrouter.urlopen", side_effect=[dropped, reply()]) as mock_urlopen:
            self.assertEqual(call_model(), [])
        self.assertEqual(mock_urlopen.call_count, 2)

        bad = io.BytesIO(json.dumps({"choices": [{"message": {"content": "not json"}}], "usage": "invalid"}).encode())
        trace.start()
        with patch("src.models.openrouter.urlopen", return_value=bad):
            with self.assertRaises(ValueError):
                call_model()
        calls = trace.stop()["model_calls"]
        self.assertEqual(calls[0]["error"], "ValueError")


if __name__ == "__main__":
    unittest.main()

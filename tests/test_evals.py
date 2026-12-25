import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evals import __main__ as evals


class OfflineEvalTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.folder / "evals.json"

    def test_offline_suite_matches_all_expectations(self):
        stdout = io.StringIO()
        with patch("sys.stdout", stdout):
            code = evals.main(["--output", str(self.output)])
        self.assertEqual(code, 0)
        report = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(report["mode"], "offline")
        self.assertGreaterEqual(report["total"], 6)
        self.assertEqual(report["passed"], report["total"])
        self.assertEqual(report["accuracy"], 1.0)
        self.assertTrue(all(result["matched"] for result in report["results"]))
        self.assertIn("Offline evals:", stdout.getvalue())

    def test_accuracy_calculation_and_failure_exit_code_on_mismatch(self):
        cases = evals.load_cases()[:2]
        cases[0] = dict(cases[0], expect_pass=False)
        cases_path = self.folder / "mismatch_cases.json"
        cases_path.write_text(json.dumps(cases), encoding="utf-8")

        with patch("sys.stdout", io.StringIO()):
            code, report = evals.run_offline(cases_path, self.output)

        self.assertEqual(code, 1)
        self.assertEqual(report["total"], 2)
        self.assertEqual(report["passed"], 1)
        self.assertEqual(report["accuracy"], 0.5)
        self.assertFalse(report["results"][0]["matched"])
        self.assertTrue(report["results"][1]["matched"])

    def test_live_mode_refuses_to_run_without_api_key(self):
        stderr = io.StringIO()
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}, clear=False):
            with patch("src.models.openrouter.urlopen") as http, patch("sys.stderr", stderr):
                code = evals.main(["--live", "--models", "claude-sonnet", "--output", str(self.output)])
        self.assertEqual(code, 1)
        self.assertIn("OPENROUTER_API_KEY", stderr.getvalue())
        http.assert_not_called()
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()

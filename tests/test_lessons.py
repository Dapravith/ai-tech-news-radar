import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src.agent import lessons, private_trends
from src.api import radar_bot
from src.harness import __main__ as harness


class LessonsStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = self.tmp / "lessons.json"

    def test_add_list_dedupe_and_remove(self):
        self.assertEqual(lessons.load_lessons(self.store), [])
        first = lessons.add_lesson("  Keep Khmer leads   short. ", scope="khmer", path=self.store)
        self.assertEqual(first["id"], "L1")
        self.assertEqual(first["text"], "Keep Khmer leads short.")
        dup = lessons.add_lesson("keep khmer leads short.", scope="khmer", path=self.store)
        self.assertEqual(dup["id"], "L1")
        second = lessons.add_lesson("Prefer official release notes.", scope="digest", path=self.store)
        self.assertEqual(second["id"], "L2")
        self.assertTrue(lessons.remove_lesson("l1", path=self.store))
        self.assertFalse(lessons.remove_lesson("L99", path=self.store))
        self.assertEqual([e["id"] for e in lessons.load_lessons(self.store)], ["L2"])

    def test_validation_and_capacity_limits(self):
        with self.assertRaises(ValueError):
            lessons.add_lesson("   ", path=self.store)
        with self.assertRaises(ValueError):
            lessons.add_lesson("x" * (lessons.MAX_CHARS + 1), path=self.store)
        with self.assertRaises(ValueError):
            lessons.add_lesson("Valid", scope="unknown", path=self.store)
        for i in range(lessons.MAX_LESSONS):
            lessons.add_lesson(f"Lesson {i}", path=self.store)
        with self.assertRaises(ValueError):
            lessons.add_lesson("One too many", path=self.store)

    def test_corrupt_store_fails_closed(self):
        self.store.write_text('{"lessons": "bad"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            lessons.load_lessons(self.store)

    def test_format_lessons_respects_scope(self):
        self.assertEqual(lessons.format_lessons("khmer", path=self.store), "")
        lessons.add_lesson("Global rule", scope="all", path=self.store)
        lessons.add_lesson("Khmer rule", scope="khmer", path=self.store)
        lessons.add_lesson("Digest rule", scope="digest", path=self.store)
        khmer_block = lessons.format_lessons("khmer", path=self.store)
        self.assertIn("- Global rule", khmer_block)
        self.assertIn("- Khmer rule", khmer_block)
        self.assertNotIn("Digest rule", khmer_block)

    def test_private_trends_injects_lessons_into_write_and_review_only(self):
        lessons.add_lesson("Avoid passive voice in Khmer", scope="khmer", path=self.store)
        with (patch.object(lessons, "LESSONS_PATH", self.store),
              patch.dict(os.environ, {"OPENROUTER_API_KEY": "test", "RADAR_VERIFY_MODEL": "claude"}, clear=True),
              patch.object(private_trends, "complete", return_value=[]) as mock_complete):
            private_trends.model(private_trends.WRITE, [])
            private_trends.model(private_trends.REVIEW, [])
            private_trends.model(private_trends.VERIFY, [])
        prompts = [call.args[0] for call in mock_complete.call_args_list]
        self.assertIn("Avoid passive voice in Khmer", prompts[0])
        self.assertIn("Avoid passive voice in Khmer", prompts[1])
        self.assertNotIn("Avoid passive voice in Khmer", prompts[2])

    def test_harness_cli_remember_lessons_forget(self):
        with patch.object(lessons, "LESSONS_PATH", self.store):
            with patch("sys.stdout", io.StringIO()) as out:
                self.assertEqual(harness.main(["remember", "Use plain Khmer", "--scope", "khmer"]), 0)
            self.assertIn("Saved L1 (khmer)", out.getvalue())
            with patch("sys.stdout", io.StringIO()) as out:
                self.assertEqual(harness.main(["lessons"]), 0)
            self.assertIn("L1 [khmer]: Use plain Khmer", out.getvalue())
            with patch("sys.stdout", io.StringIO()) as out:
                self.assertEqual(harness.main(["forget", "L1"]), 0)
            self.assertIn("Removed L1", out.getvalue())
            with patch("sys.stderr", io.StringIO()):
                self.assertEqual(harness.main(["forget", "L1"]), 1)

    def test_radar_bot_remember_lessons_forget_commands(self):
        sent = []

        def fake_api(token, method, **args):
            if method == "getMe":
                return {"id": 99}
            if method == "sendMessage":
                sent.append(args["text"])
                return {"message_id": len(sent), "chat": {"type": "private", "id": 123}}
            return {}

        with (patch.object(lessons, "LESSONS_PATH", self.store),
              patch.object(radar_bot, "telegram", side_effect=fake_api)):
            bot = radar_bot.Bot("token", "123")
            now = int(time.time())
            base = {"chat": {"type": "private", "id": 123}, "from": {"id": 123}, "date": now}
            bot.handle({"message": {**base, "text": "/remember Explain acronyms briefly"}})
            bot.handle({"message": {**base, "text": "/lessons"}})
            bot.handle({"message": {**base, "text": "/forget L1"}})
            bot.handle({"message": {**base, "text": "/lessons"}})
        self.assertIn("Saved lesson L1: Explain acronyms briefly", sent[0])
        self.assertIn("L1 [all]: Explain acronyms briefly", sent[1])
        self.assertIn("Removed lesson L1.", sent[2])
        self.assertIn("No saved lessons yet.", sent[3])


if __name__ == "__main__":
    unittest.main()

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from src.agent.memory import merge_history, read_state, save_state


class DeliveryMemoryTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.json"

    def test_empty_sections_are_independent(self):
        state = read_state(self.path, "seen", "slots")
        state["seen"]["story"] = "sent"
        self.assertEqual(state["slots"], {})

    def test_invalid_history_cannot_be_treated_as_empty(self):
        for content in ("[]", "{}", '{"seen": []}', "incomplete"):
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.path.write_text(content)
                read_state(self.path, "seen")

    def test_failed_serialization_preserves_previous_delivery(self):
        original = {"seen": {"ព័ត៌មាន": "sent"}}
        save_state(original, self.path)
        with self.assertRaises(TypeError):
            save_state({"seen": object()}, self.path)
        self.assertEqual(read_state(self.path, "seen"), original)

    def test_stale_replay_keeps_latest_delivery_across_timezones(self):
        latest = "2026-12-24T02:00:00+00:00"
        earlier = "2026-12-24T08:00:00+07:00"
        current = {"__last_delivered_at__": latest, "shared": latest}
        snapshot = {"__last_delivered_at__": earlier, "shared": earlier, "other": earlier}
        expected = dict(current, other=earlier)
        self.assertEqual(merge_history(current, snapshot), expected)
        self.assertEqual(merge_history(snapshot, current), expected)

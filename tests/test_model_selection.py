import io
import json
import os
import unittest
from unittest.mock import patch

from src.agent import news_radar, private_trends as agent, visual_news
from src.models.openrouter import complete


class ModelSelectionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"OPENROUTER_API_KEY": "offline"}, clear=True))
        self.models = []

        def respond(request, timeout):
            self.models.append(json.loads(request.data)["model"])
            return io.BytesIO(b'{"choices":[{"message":{"content":"[]"}}]}')

        self.http = self.enterContext(patch("src.models.openrouter.urlopen", side_effect=respond))

    def run_roles(self):
        agent.model(agent.WRITE, [])
        agent.model(agent.REVIEW, [])
        news_radar.ai_summarize([])
        visual_news.apply_khmer_translation([dict(id="1", title="Tech", publisher="Example", source_kind="direct", excerpt="")])

    def test_empty_actions_variables_preserve_defaults(self):
        os.environ.update(RADAR_MODEL="", RADAR_REVIEW_MODEL=" ", RADAR_DIGEST_MODEL="",
                          VISUAL_TRANSLATION_MODEL="")
        self.run_roles()
        self.assertEqual(self.models, ["openai/gpt-4.1-mini"] * 2 + ["openrouter/free"] * 2)

    def test_independent_roles(self):
        os.environ.update(RADAR_MODEL="Gemini", RADAR_REVIEW_MODEL="Claude",
                          RADAR_DIGEST_MODEL="ChatGPT", VISUAL_TRANSLATION_MODEL="free")
        self.run_roles()
        self.assertEqual(self.models, ["google/gemini-3.5-flash", "anthropic/claude-sonnet-4.6",
                                       "openai/gpt-4.1-mini", "openrouter/free"])

    def test_explicit_model_id_inherited_by_reviewer(self):
        os.environ["RADAR_MODEL"] = " provider/Custom-model:free "
        agent.model(agent.REVIEW, [])
        self.assertEqual(self.models, ["provider/Custom-model:free"])

    def test_unknown_preset_never_sends_data(self):
        os.environ["RADAR_MODEL"] = "missing"
        with self.assertRaises(ValueError):
            agent.model(agent.WRITE, [])
        self.http.assert_not_called()

    def test_complete_requests_structured_json_output(self):
        complete("Return items", "Test", key="offline", model="google/gemini-3.5-flash",
                 max_tokens=600)
        payload = json.loads(self.http.call_args.args[0].data)
        self.assertEqual(payload["response_format"], {"type": "json_object"})

    def test_unavailable_reviewer_blocks_publication(self):
        os.environ.update(RADAR_MODEL="gemini", RADAR_REVIEW_MODEL="claude")
        self.http.side_effect = [
            io.BytesIO(json.dumps({"choices": [{"message": {"content": json.dumps([
                {"id": "S1", "title": "Draft"}])}}]}).encode()),
            TimeoutError(),
        ]
        with self.assertRaisesRegex(RuntimeError, "Khmer review failed"):
            agent.edit([dict(title="Tech", summary="A new software release.", category="Technology")])
        self.assertEqual(self.http.call_count, 2)


class QualityGateTests(unittest.TestCase):
    EVIDENCE = {label: dict(id=label, title="Tech", summary={"P1": "A new software release."})
                for label in ("S1", "S2")}

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"RADAR_MODEL": "gemini", "RADAR_REVIEW_MODEL": "claude"},
                                     clear=True))
        self.model = self.enterContext(patch.object(agent, "model"))

    def replies(self, *batches):
        self.model.side_effect = [[dict(item, id=label) for label, item in batch] for batch in batches]

    def test_coding_and_frontier_presets(self):
        os.environ.update(RADAR_MODEL="Claude-Opus", RADAR_REVIEW_MODEL="codex", RADAR_VERIFY_MODEL="gemini-pro")
        self.assertEqual([agent.role_model(prompt) for prompt in (agent.WRITE, agent.REVIEW, agent.VERIFY)],
                         ["anthropic/claude-opus-5.6", "openai/gpt-5.3-codex", "google/gemini-4-argon"])

    def test_verifier_is_off_unless_configured(self):
        self.replies([("S1", {"title": "Draft"})], [("S1", {"approved": True})])
        self.assertEqual(list(agent.review_drafts(self.EVIDENCE)), ["S1"])
        self.assertEqual(self.model.call_count, 2)

    def test_verifier_must_confirm_each_approved_copy(self):
        os.environ["RADAR_VERIFY_MODEL"] = "claude-opus"
        self.replies([("S1", {"title": "A"}), ("S2", {"title": "B"})],
                     [("S1", {"approved": True, "title": "A"}), ("S2", {"approved": True, "title": "B"})],
                     [("S1", {"approved": True}), ("S2", {"approved": "yes"})])
        self.assertEqual(list(agent.review_drafts(self.EVIDENCE)), ["S1"])
        prompt, copies, model_id = self.model.call_args.args
        self.assertEqual((prompt, model_id), (agent.VERIFY, "anthropic/claude-opus-5.6"))
        self.assertNotIn("approved", copies[0]["draft"])

    def test_reply_naming_unknown_story_rejects_batch(self):
        self.replies([("S1", {"title": "A"})], [("S1", {"approved": True}), ("S9", {"approved": True})])
        self.assertEqual(agent.review_drafts(self.EVIDENCE), {})

    def test_reply_with_unhashable_id_rejects_batch_without_crashing(self):
        self.model.side_effect = [[{"id": ["S1"], "title": "A"}]]
        self.assertEqual(agent.review_drafts(self.EVIDENCE), {})

    def test_pass_rates_are_recorded_per_stage(self):
        from src.harness import trace
        self.replies([("S1", {"title": "A"})], [("S1", {"approved": False})])
        trace.start()
        agent.review_drafts(self.EVIDENCE)
        gates = trace.stop()["quality_gates"]
        self.assertEqual([(g["stage"], g["model"], g["pass_rate"]) for g in gates],
                         [("write", "google/gemini-3.5-flash", 0.5), ("review", "anthropic/claude-sonnet-4.6", 0.0)])

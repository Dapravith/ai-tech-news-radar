import io
import json
import os
import unittest
from unittest.mock import patch

from src.agent import news_radar, private_trends as agent, visual_news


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

    def test_gemini_uses_json_mode(self):
        os.environ["RADAR_MODEL"] = "gemini"
        agent.model(agent.WRITE, [])
        body = json.loads(self.http.call_args.args[0].data)
        self.assertEqual(body["response_format"]["type"], "json_object")
        self.assertEqual(body["reasoning"]["effort"], "low")

    def test_reject_invalid_ids_before_network(self):
        for name in ("https://example.org", "foo//bar", "foo/bar/baz", "foo/ "):
            os.environ["RADAR_MODEL"] = name
            with self.assertRaises(ValueError):
                agent.model(agent.WRITE, [])
        self.http.assert_not_called()

    def test_review_rejects_ambiguous_json(self):
        valid = '{"items":[{"approved":true}]}'
        cases = [valid + '{"items":[]}', valid[:-1], '{"rejected":' + valid + '}',
                 '{"items":[{"approved":false,"approved":true}]}']
        for content in cases:
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.http.side_effect = [io.BytesIO(json.dumps({
                    "choices": [{"message": {"content": content}}]}).encode())]
                agent.model(agent.REVIEW, [])

    def test_review_rejects_incomplete_generation(self):
        for reason in ("length", "error", "content_filter"):
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                self.http.side_effect = [io.BytesIO(json.dumps({"choices": [{
                    "finish_reason": reason, "message": {"content": "[]"}}]}).encode())]
                agent.model(agent.REVIEW, [])

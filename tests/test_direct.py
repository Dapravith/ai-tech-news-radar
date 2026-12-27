"""Offline end-to-end test of scheduled publishing, including actual CLI process boundaries."""
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from src.agent import private_trends as agent, scheduled_reviews
from src.models import direct
from src.harness import trace

RSS = b"""<rss><channel><item><title>AI software launches</title>
<link>https://www.bbc.com/news/software</link><pubDate>Sat, 26 Dec 2026 05:45:00 GMT</pubDate>
<description>The new AI software is available now. The app supports Khmer.
It works without an internet connection.</description></item></channel></rss>"""
STORY = dict(id='S1', title='កម្មវិធីបញ្ញាសិប្បនិម្មិតថ្មី', approved=True,
             lead='កម្មវិធីថ្មីនេះអាចប្រើបានហើយ។', lead_quote='P1',
             points=[dict(text='កម្មវិធីនេះគាំទ្រភាសាខ្មែរ។', quote='P2')],
             question='តើត្រូវភ្ជាប់អ៊ីនធឺណិតដើម្បីប្រើកម្មវិធីនេះទេ?',
             answer='អ្នកអាចប្រើកម្មវិធីនេះដោយមិនចាំបាច់ភ្ជាប់អ៊ីនធឺណិត។', answer_quote='P3')


def response(value):
    return io.BytesIO(json.dumps(value).encode())


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.root / 'history.json'
        self.enterContext(patch.dict(os.environ, {
            'PATH': str(self.root), 'RADAR_PROVIDER': 'gemini',
            'GEMINI_API_KEY': 'google', 'ANTHROPIC_API_KEY': 'anthropic', 'CODEX_API_KEY': 'openai',
            'RADAR_BOT_TOKEN': 'offline', 'TELEGRAM_CHAT_ID': '123',
        }, clear=True))
        self.enterContext(patch.object(agent, 'utc_now', return_value=datetime(2026, 12, 26, 6, tzinfo=timezone.utc)))
        self.enterContext(patch.object(agent, 'SOURCES', [('BBC Technology', 'https://www.bbc.com/feed')]))
        self.enterContext(patch.object(agent, 'urlopen', side_effect=lambda *a, **k: io.BytesIO(RSS)))
        self.enterContext(patch.object(agent, 'build_opener')).return_value.open.side_effect = TimeoutError
        self.enterContext(patch('src.models.openrouter.urlopen', side_effect=AssertionError('Unexpected fallback')))
        self.google = self.enterContext(patch.object(direct, 'build_opener')).return_value.open
        self.google.side_effect = self.gemini
        self.posts = []
        self.enterContext(patch('src.api.media.urlopen', side_effect=self.telegram))
        self.enterContext(patch.object(sys, 'argv', ['scheduled_reviews', '--state', str(self.state), '--publish']))

    def gemini(self, request, timeout):
        self.assertIn('https://generativelanguage.googleapis.com/v1beta/models/gemini-', request.full_url)
        self.assertEqual(request.get_header('X-goog-api-key'), 'google')
        body = json.loads(request.data)
        self.assertEqual(body['generationConfig']['responseMimeType'], 'application/json')
        item = dict(STORY, lead='កម្មវិធីនេះចេញនៅឆ្នាំ ២០២៧។') if self.google.call_count == 2 else STORY
        return response({'candidates': [{'finishReason': 'STOP', 'content': {
            'parts': [{'text': json.dumps({'items': [item]})}]}}]})

    def telegram(self, request, timeout):
        data = json.loads(request.data)
        method = request.full_url.split('/')[-1]
        if method == 'getMe':
            result = {'id': 45}
        elif method == 'getChatMember':
            result = dict(status='administrator', can_post_messages=True)
        else:
            self.assertEqual(method, 'sendMessage')
            if data['chat_id'] == '@agenttexh':
                self.posts.append(data['text'])
                result = dict(message_id=99, chat=dict(type='channel', username='agenttexh'))
            else:
                self.assertEqual(data['chat_id'], 123)
                result = dict(message_id=100, chat=dict(type='private', id=123))
        return response(dict(ok=True, result=result))

    def stub_cli(self, binary, key):
        path = self.root / binary
        path.write_text(f"""#!{sys.executable}
import json, os, sys
assert [k for k in os.environ if k.endswith('_API_KEY')] == ['{key}']
assert 'RADAR_BOT_TOKEN' not in os.environ
assert os.getcwd() == os.environ['HOME']
assert 'AI software launches' in sys.stdin.read()
text = {json.dumps({'items': [STORY]})!r}
if '{binary}' == 'claude':
    assert '--bare' in sys.argv and sys.argv[sys.argv.index('--tools') + 1] == ''
    print(json.dumps(dict(subtype='success', is_error=False, result=text)))
else:
    assert 'read-only' in sys.argv and 'shell_tool' in sys.argv
    open(sys.argv[sys.argv.index('--output-last-message') + 1], 'w').write(text)
""")
        path.chmod(0o700)

    def test_rss_to_telegram_for_every_primary_and_mixed_roles(self):
        self.stub_cli('claude', 'ANTHROPIC_API_KEY')
        self.stub_cli('codex', 'CODEX_API_KEY')
        for primary, review, verify in [('gemini', '', ''), ('claude-code', '', ''),
                                        ('codex', '', ''), ('gemini', 'claude-code', 'codex')]:
            with self.subTest(primary=primary, review=review), patch.dict(
                    os.environ, RADAR_PROVIDER=primary, RADAR_REVIEW_PROVIDER=review, RADAR_VERIFY_PROVIDER=verify):
                self.posts.clear()
                self.google.reset_mock()
                self.state.unlink(missing_ok=True)
                with self.assertLogs(level='INFO') as logs:
                    trace.start()
                    try:
                        self.assertEqual(scheduled_reviews.main(), 0)
                    finally:
                        metrics = trace.stop()['metrics']
                    self.assertEqual(metrics['posts'], 1)
                    self.assertEqual(metrics['feeds_ready'], 1)
                    if primary == 'gemini' and not review:
                        self.assertEqual(metrics['corrected'], 1)
                    self.assertEqual(scheduled_reviews.main(), 0)
                self.assertEqual(len(self.posts), 1)
                self.assertIn(STORY['answer'], self.posts[0])
                self.assertNotIn('២០២៧', self.posts[0])
                self.assertNotIn('https:', self.posts[0])
                self.assertIn('https://t.me/agenttexh/99', str(logs.output))
                self.assertEqual(self.google.call_count, 1 if review else 3 if primary == 'gemini' else 0)

    def test_blocked_partial_duplicate_and_billing_fail_closed(self):
        for bad in [response({'candidates': []}), response({'candidates': [{'finishReason': 'MAX_TOKENS'}]}),
                    response({'candidates': [{'finishReason': 'STOP', 'content': {
                        'parts': [{'text': '{"items":[],"items":[]}'}]}}]}),
                    HTTPError('https://generativelanguage.googleapis.com/test', 402, 'blocked', {}, None)]:
            self.google.reset_mock()
            self.google.side_effect = [bad]
            with self.assertRaises(RuntimeError):
                scheduled_reviews.main()
            self.assertEqual(self.google.call_count, 1)
            self.assertFalse(self.state.exists())
            self.assertFalse(self.posts)

    def test_slow_gemini_review_stops_without_retry_or_telegram(self):
        reply = response({'candidates': [{'finishReason': 'STOP', 'content': {
            'parts': [{'text': json.dumps({'items': [STORY]})}]}}]})
        self.google.side_effect = [reply, TimeoutError()]
        with self.assertRaises(RuntimeError):
            scheduled_reviews.main()
        self.assertEqual(self.google.call_count, 2)
        self.assertEqual(self.google.call_args.kwargs['timeout'], 60)
        self.assertFalse(self.posts)
        self.assertFalse(self.state.exists())

    def test_missing_review_key_stops_before_writer(self):
        with patch.dict(os.environ, RADAR_REVIEW_PROVIDER='claude-code', ANTHROPIC_API_KEY=''):
            with self.assertRaises(RuntimeError):
                scheduled_reviews.main()
        self.google.assert_not_called()
        self.assertFalse(self.posts)

    def test_missing_cli_or_key_never_switches_provider(self):
        for provider in ('codex', 'claude-code', 'gemini', 'unknown'):
            with patch.dict(os.environ, RADAR_PROVIDER=provider, GEMINI_API_KEY=''):
                with self.assertRaises(RuntimeError):
                    scheduled_reviews.main()
        self.google.assert_not_called()
        self.assertFalse(self.posts)

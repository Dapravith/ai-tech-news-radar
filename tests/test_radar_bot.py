import time
import unittest
from unittest.mock import patch

import radar_bot as r


class TestBot(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.closed = False
        self.ready = True
        self.updates = []
        self.enterContext(patch.object(r, 'telegram', side_effect=self.api))
        self.report = self.enterContext(patch.object(r, 'report', return_value="សួស្តី & news"))
        self.bot = r.Bot('test', '123')
        self.msg = {'chat': dict(id=123, type='private'), 'from': dict(id=123),
                    'text': '/post tech', 'date': int(time.time()), 'message_id': 7}

    def api(self, token, method, **kw):
        self.calls.append((method, kw))
        if method == 'getMe':
            return dict(id=45)
        if method == 'getUpdates':
            return self.updates
        if method == 'getChatMember':
            return dict(status='administrator', can_post_messages=self.ready)
        if method == 'editMessageText':
            if self.closed:
                raise RuntimeError('unchanged message')
            self.closed = True
        if method == 'sendMessage':
            return dict(message_id=8, text=kw['text'])
        return {}

    def posts(self):
        return [v['text'] for k,v in self.calls if k == 'sendMessage' and v['chat_id'] == r.CHANNEL]

    def draft(self):
        self.bot.handle(dict(message=self.msg))
        self.assertFalse(self.posts())
        button = self.calls[-1][1]['reply_markup']['inline_keyboard'][0][0]
        return {'from': dict(id=123), 'data': button['callback_data'],
                'message': {**self.msg, 'from': dict(id=45), 'message_id': 8,
                            'text': self.report.return_value}}

    def test_exact_and_single_use(self):
        q = self.draft()
        self.bot.handle(dict(callback_query=q))
        with self.assertRaises(RuntimeError):
            self.bot.handle(dict(callback_query=q))
        self.assertEqual(self.posts(), [self.report.return_value])
        self.report.assert_called_once_with('tech', True)

    def test_refuse_untrusted_or_expired(self):
        q = self.draft()
        for change in [dict(text='changed'), dict(message_id=22), dict(date=1),
                       {'from': dict(id=55)}, dict(chat=dict(id=123,type='group'))]:
            self.bot.handle(dict(callback_query={**q,'message':{**q['message'],**change}}))
        for change in [{'from':dict(id=1)}, dict(data='publish:fake')]:
            self.bot.handle(dict(callback_query={**q,**change}))
        self.assertFalse(self.closed)
        self.assertFalse(self.posts())

    def test_permission(self):
        self.ready = False
        self.bot.handle(dict(callback_query=self.draft()))
        self.assertFalse(self.posts())

    def test_commands(self):
        for command in ('/start','/help','/status','/news','/tech','/cambodia'):
            self.bot.handle(dict(message=dict(self.msg,text=command)))
        self.assertEqual(self.report.call_count, 3)
        self.assertFalse(self.posts())

    def test_ignore_foreign_chat(self):
        for chat in [dict(id=12,type='private'),dict(id=123,type='group')]:
            self.bot.handle(dict(message=dict(self.msg,chat=chat)))
        self.report.assert_not_called()

    def test_offset(self):
        self.updates = [dict(update_id=99,message=self.msg)]
        self.bot.poll()
        self.assertEqual(self.calls[3][1]['offset'],100)
        self.assertEqual(self.calls[4][0],'sendMessage')

    def test_webhook_conflict(self):
        with patch.object(self.bot,'api',return_value={'url':'existing'}) as api:
            with self.assertRaises(RuntimeError):
                self.bot.poll()
            api.assert_called_once_with('getWebhookInfo')

    def test_delayed_plain_post(self):
        msg = dict(self.msg, text="/post", date=int(time.time())-4000)
        self.bot.handle(dict(message=msg))
        self.report.assert_called_once_with('news', True)
        self.assertEqual(self.bot.drafts, 1)
        self.assertEqual(self.calls[-1][0], 'editMessageReplyMarkup')
        self.assertFalse(self.posts())

    def test_expired_post_and_approval(self):
        self.bot.handle(dict(message=dict(self.msg, text="/post", date=1)))
        self.report.assert_not_called()
        self.assertIn('/post', self.calls[-1][1]['text'])
        q = self.draft()
        q['message']['date'] = int(time.time()) - 1900
        self.bot.handle(dict(callback_query=q))
        self.assertFalse(self.posts())

    def test_poll_ack_one_by_one(self):
        self.updates = [dict(update_id=i,message=dict(self.msg,text='/help')) for i in [90,95]]
        self.bot.poll()
        self.assertEqual([v.get('offset') for k,v in self.calls if k=='getUpdates'], [None,91,96])

    def test_empty_review_explained(self):
        self.report.return_value = None
        self.bot.handle(dict(message=self.msg))
        self.assertIn('២៤', self.calls[-1][1]['text'])
        self.assertFalse(self.posts())

    def test_listen_after_idle(self):
        with patch.object(r.time, 'monotonic', side_effect=[0,0,15,15,30]):
            self.bot.poll(listen_seconds=30)
        self.assertEqual([v['timeout'] for k,v in self.calls if k=='getUpdates'], [15,15])

    def test_channel_change_requires_fresh_approval(self):
        with patch.object(r, 'CHANNEL', '@dailynewsagents'):
            old = self.draft()
        self.bot.handle(dict(callback_query=old))
        self.assertFalse(self.closed)
        fresh = self.draft()
        button = self.calls[-1][1]['reply_markup']['inline_keyboard'][0][0]
        self.assertIn('@agenttexh', button['text'])
        self.bot.handle(dict(callback_query=fresh))
        channels = [args['chat_id'] for method, args in self.calls
                    if method == 'sendMessage' and args['chat_id'] != 123]
        self.assertEqual(channels, ['@agenttexh'])
        self.assertIn('https://t.me/agenttexh/', self.calls[-1][1]['text'])

import time
import unittest
from unittest.mock import patch

from src.api import radar_bot as r


class TestBot(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.closed = False
        self.ready = True
        self.updates = []
        self.enterContext(patch.object(r, 'telegram', side_effect=self.api))
        self.story = {"text":"សួស្តី & news","url":"https://www.bbc.com/news/article"}
        self.report = self.enterContext(patch.object(r, 'report', side_effect=lambda topic, draft: self.story if draft else [self.story]))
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
        if method in ('editMessageText', 'editMessageCaption'):
            if self.closed:
                raise RuntimeError('unchanged message')
            self.closed = True
        if method == 'sendPhoto':
            return dict(chat={"type": "channel", "username": "agenttexh"}, message_id=9, caption=kw['caption'],
                        photo=[dict(file_id='telegram-file', file_unique_id='image-A')])
        if method == 'sendMessage':
            chat = ({"type": "private", "id": 123} if kw["chat_id"] == 123
                    else {"type": "channel", "username": "agenttexh"})
            return dict(chat=chat, message_id=8, text=kw['text'])
        return {}

    def posts(self):
        return [v['text'] for k,v in self.calls if k == 'sendMessage' and v['chat_id'] == r.CHANNEL]

    def draft(self):
        self.bot.handle(dict(message=self.msg))
        self.assertFalse(self.posts())
        button = self.calls[-1][1]['reply_markup']['inline_keyboard'][1][0]
        return {'from': dict(id=123), 'data': button['callback_data'],
                'message': {**self.msg, 'from': dict(id=45), 'message_id': 8,
                            'text': self.story["text"], 'reply_markup': self.calls[-1][1]['reply_markup']}}

    def test_exact_and_single_use(self):
        q = self.draft()
        self.bot.handle(dict(callback_query=q))
        with self.assertRaises(RuntimeError):
            self.bot.handle(dict(callback_query=q))
        self.assertEqual(self.posts(), [self.story["text"]])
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
        self.report.side_effect = None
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
        button = self.calls[-1][1]['reply_markup']['inline_keyboard'][1][0]
        self.assertIn('@agenttexh', button['text'])
        self.bot.handle(dict(callback_query=fresh))
        channels = [args['chat_id'] for method, args in self.calls
                    if method == 'sendMessage' and args['chat_id'] != 123]
        self.assertEqual(channels, ['@agenttexh'])
        self.assertIn('https://t.me/agenttexh/', self.calls[-1][1]['text'])

    def test_photo_is_bound_to_approved_caption(self):
        self.story["photo"] = "https://i.guim.co.uk/img/story.jpg"
        self.bot.handle(dict(message=self.msg))
        button = self.calls[-1][1]["reply_markup"]["inline_keyboard"][1][0]
        msg = dict(self.msg, message_id=9, caption=self.story['text'],
                   photo=[dict(file_id='telegram-file', file_unique_id='image-A')])
        msg['reply_markup'] = self.calls[-1][1]['reply_markup']
        msg.pop('text')
        msg['from'] = dict(id=45)

        def approve(message):
            self.bot.handle(dict(callback_query={'from': dict(id=123), 'message': message,
                                                  'data': button['callback_data']}))
        approve(dict(msg, caption="Changed"))
        approve(dict(msg, photo=[dict(file_id='other',file_unique_id='image-B')]))
        self.assertFalse(self.closed)
        approve(msg)
        with self.assertRaises(RuntimeError):
            approve(msg)
        photos = [v for k,v in self.calls if k=='sendPhoto' and v['chat_id']==r.CHANNEL]
        self.assertEqual(photos, [dict(chat_id='@agenttexh', photo='telegram-file',
                                       caption=self.story['text'])])
        self.assertFalse(self.posts())

    def test_owner_photo_requires_new_approval(self):
        q = self.draft()
        msg = q['message']
        msg['reply_markup'] = self.calls[-1][1]['reply_markup']
        self.bot.handle(dict(message=dict(self.msg, reply_to_message=msg, photo=[dict(file_id='mine')])))
        self.assertEqual(self.calls[-2][1]['photo'], 'mine')
        self.assertEqual(self.calls[-2][1]['chat_id'], 123)
        self.assertEqual(self.calls[-2][1]['caption'], msg['text'])
        self.assertNotEqual(q['data'], self.calls[-1][1]['reply_markup']['inline_keyboard'][1][0]['callback_data'])
        self.assertFalse(self.posts())

    def test_image_selection(self):
        from src.agent.private_trends import dated_feed
        raw = b"""<rss><channel><item><title>AI</title><link>https://www.theguardian.com/a</link>
        <pubDate>2026-12-21T20:00:00Z</pubDate>
        <content width="720" url="https://i.guim.co.uk/a.jpg"/>
        <thumbnail width="240" url="https://i.guim.co.uk/b.jpg"/>
        <content width="800" url="https://i.guim.co.uk/logo.jpg"/>
        <content width="1000" url="https://i.guim.co.uk.fake.com/wrong.jpg"/>
        </item><item><title>AI 2</title><link>https://www.theguardian.com/b</link>
        <pubDate>2026-12-21T21:00:00Z</pubDate></item></channel></rss>"""
        rows = dated_feed(raw,'The Guardian Technology')
        self.assertEqual([x['photo'] for x in rows], ['https://i.guim.co.uk/a.jpg',None])

    def test_private_image_fallback(self):
        from src.api.media import private_photo, PhotoRejected
        from unittest.mock import Mock
        api = Mock(side_effect=PhotoRejected)
        self.assertIsNone(private_photo(api, 123, 'photo', 'ក'*1025))
        api.assert_not_called()
        self.assertIsNone(private_photo(api, 123, 'photo', 'ខ្មែរ'))
        api.assert_called_once()
        api.side_effect = RuntimeError
        with self.assertRaises(RuntimeError):
            private_photo(api, 123, 'photo', 'ខ្មែរ')

    def test_incomplete_photo_confirmation_cannot_fall_back_to_text(self):
        receipt = dict(message_id=12, chat=dict(type="channel", username="agenttexh"))
        with patch.object(self.bot, "can_post", return_value=True), patch.object(
                self.bot, "api", return_value=receipt) as api:
            with self.assertRaisesRegex(RuntimeError, "sendPhoto unavailable"):
                self.bot.send_channel("news", "photo")
            self.assertEqual(api.call_count, 1)
            self.assertEqual(self.bot.drafts, 0)

    def test_missing_owner_receipt_does_not_resend_news(self):
        with patch.object(self.bot, "send_channel", return_value={"message_id": 88}) as send:
            with patch.object(self.bot, "api", return_value={}):
                self.bot.publish("news", None, self.story["url"])
            send.assert_called_once()
            self.assertTrue(self.bot.receipt_failed)

    def test_poll_transient_failure(self):
        self.updates = [dict(update_id=99, message=self.msg)]
        with patch.object(self.bot, 'api', side_effect=[{}, RuntimeError('getUpdates unavailable'),
                                                        self.updates, [],
                                                        dict(message_id=7, chat=dict(type="private", id=123)),
                                                        dict(message_id=8, text="ok", chat=dict(type="private", id=123)), {}]), \
                patch.object(r.time, 'sleep') as delay:
            self.bot.poll()
            delay.assert_called_once_with(1)
        self.report.assert_called_once()
        self.assertEqual(self.bot.drafts, 1)

    def test_url_visible_only_during_review_and_bound_to_draft(self):
        q = self.draft()
        buttons = q['message']['reply_markup']['inline_keyboard']
        self.assertEqual(buttons[0][0]['url'],self.story['url'])
        buttons[0][0]['url'] = 'https://www.bbc.com/other'
        self.bot.handle(dict(callback_query=q))
        self.assertFalse(self.closed)
        buttons[0][0]['url'] = self.story['url']
        self.bot.handle(dict(callback_query=q))
        public = next(v for k,v in self.calls if k=='sendMessage' and v['chat_id']==r.CHANNEL)
        self.assertNotIn('reply_markup',public)
        self.assertNotIn('https://',public['text'])

    def test_receipt_and_correction(self):
        self.bot.publish(self.story['text'], 'image', self.story['url'])
        receipt = self.calls[-1][1]
        self.assertEqual(receipt['chat_id'], 123)
        self.assertEqual(receipt['reply_markup']['inline_keyboard'][0][1]['url'], 'https://t.me/agenttexh/9')
        original = {**self.msg, **receipt, 'from':dict(id=45)}
        request = {**self.msg, 'text':'/edit Check translation', 'reply_to_message':original}
        item = dict(self.story,text='អត្ថបទថ្មី')
        with patch.object(r,'collect',return_value=([self.story],False)), \
                patch.object(r,'shortlist',return_value=[self.story]), \
                patch.object(r,'edit',return_value=[item]) as edit:
            self.bot.handle(dict(message=request))
            self.assertEqual(edit.call_args.kwargs['revision'][0],'Check translation')
        changes = [args for method,args in self.calls if method=='editMessageCaption']
        self.assertEqual(len(changes),1)
        self.assertEqual(changes[0]['message_id'],9)
        self.assertEqual(changes[0]['chat_id'],'@agenttexh')
        self.assertEqual(changes[0]['caption'],item['text'])
        self.assertEqual(sum(k=='sendPhoto' for k,v in self.calls),1)

    def test_recheck_rejects_wrong_owner_or_changed_source(self):
        self.bot.receipt(98,False,self.story['url'],self.story['text'])
        msg = {**self.msg, **self.calls[-1][1], 'from':dict(id=45)}
        kb = msg['reply_markup']['inline_keyboard']
        action = kb[1][0]['callback_data']
        self.assertLessEqual(len(action.encode()),64)
        with patch.object(r,'collect') as collect:
            self.bot.handle(dict(callback_query={'message':msg,'from':dict(id=1),'data':action}))
            kb[0][0]['url'] = 'https://www.bbc.com/changed'
            self.bot.handle(dict(callback_query={'message':msg,'from':dict(id=123),'data':action}))
            collect.assert_not_called()

    def test_recheck_unavailable_source_does_not_edit(self):
        self.bot.receipt(98,False,self.story['url'],self.story['text'])
        msg = {**self.msg, **self.calls[-1][1], 'from':dict(id=45)}
        action = msg['reply_markup']['inline_keyboard'][1][0]['callback_data']
        with patch.object(r,'collect',return_value=([],False)):
            self.bot.handle(dict(callback_query={'message':msg,'from':dict(id=123),'data':action}))
        self.assertFalse(any(v.get('chat_id')==r.CHANNEL for k,v in self.calls))

    def test_auto_no_permission(self):
        self.ready = False
        with self.assertRaises(RuntimeError):
            self.bot.publish('ព័ត៌មាន',None,self.story['url'])
        self.assertFalse(self.posts())

    def test_bold_utf16(self):
        from src.api.media import bold_sections
        self.assertEqual(bold_sections("⚡ A\n\n📌 ABC")[-1],dict(type='bold',offset=5,length=6))

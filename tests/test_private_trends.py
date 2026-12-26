import io
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src.agent import private_trends as agent
from src.api import radar_bot


class PrivateAgentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "seen.json"
        self.enterContext(patch.dict(os.environ, dict(TELEGRAM_BOT_TOKEN="test",
                                                     TELEGRAM_CHAT_ID="123",
                                                     OPENROUTER_API_KEY="test")))
        self.now = datetime(2026, 12, 22, 6, tzinfo=timezone.utc)
        self.clock = self.enterContext(patch.object(agent, "utc_now", return_value=self.now))
        self.row = dict(title="AI software launches", category="World",
                        source="BBC Technology", url="https://www.bbc.com/story", summary="The new AI software is available now.",
                        published=self.now)
        self.feed = self.enterContext(patch.object(agent, "collect", return_value=([self.row], False)))
        self.send = self.enterContext(patch.object(agent, "send_telegram"))

        self.item = dict(title="ក្រុមហ៊ុនដាក់ឱ្យប្រើកម្មវិធីបញ្ញាសិប្បនិម្មិតថ្មី",
                         lead="", points=[], impact="", approved=True)

        self.item.update(lead="កម្មវិធីថ្មីនេះអាចប្រើបានហើយ។", lead_quote=self.row["summary"])

        def reply(prompt, data, model_id=None):
            return [dict(self.item, id=d.get("evidence", d)["id"]) for d in data]
        self.model = self.enterContext(patch.object(agent, "model", side_effect=reply))

    def test_khmer_with_english_footer(self):
        row = dict(self.row, title="OpenAI launches new AI software", category=agent.LOCAL)
        item = dict(self.item, title="OpenAI ដាក់ឱ្យប្រើកម្មវិធី AI ថ្មី")
        result = agent.render(row, item)
        self.assertIn(item["title"], result)
        body, footer = result.rsplit("\n", 1)
        self.assertNotIn("#", body)
        self.assertEqual(footer, "#TopTechToday #CambodiaTech #AI #Cambodia")

    def test_reject_damaged_or_untranslated_copy(self):
        for title in ("New software is available now ក", "ក្រុមហ៊ុនថ្មី្",
                      "កម្មវិធីថ្មី #AI", "កម្មវិធីថ្មី�", "កម្មវិធីថ្មី ใหม่"):
            with self.subTest(title=title):
                self.assertIsNone(agent.render(self.row, dict(self.item, title=title)))

    def add_answer(self):
        self.row['summary'] += ' The app supports Khmer. The software works offline.'
        self.item.update(points=[dict(text='កម្មវិធីនេះគាំទ្រភាសាខ្មែរ។', quote='P2')],
                         question='តើត្រូវភ្ជាប់អ៊ីនធឺណិតទេ?', answer='កម្មវិធីនេះអាចដំណើរការដោយគ្មានអ៊ីនធឺណិត។', answer_quote='P3')

    def test_preview(self):
        self.add_answer()
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            agent.run(self.path)
            text = output.getvalue().strip()
            self.assertIn("📰 ប្រភព៖ BBC Technology", text)
            self.assertIn("២២ ធ្នូ ២០២៦", text)
            self.assertEqual(text.splitlines()[-1], "#TopTechToday #GlobalTech #AI")
            self.assertNotIn("http", text)
            self.assertEqual(self.model.call_count, 2)
        self.send.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_private_once(self):
        agent.run(self.path, True)
        self.assertEqual(self.send.call_args.args[2], "123")
        self.assertNotIn("www.bbc.com", self.path.read_text())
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

    def test_ai_outage(self):
        self.model.side_effect = TimeoutError
        with self.assertRaises(RuntimeError):
            agent.run(self.path, True)
        self.send.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_refusal(self):
        self.item.update(approved=False)
        agent.run(self.path, True)
        self.send.assert_not_called()

    def test_unknown_id(self):
        self.model.side_effect = [[dict(self.item, id="other")]]
        agent.run(self.path, True)
        self.send.assert_not_called()

    def test_content_limits(self):
        for lead in ["English", "ព័ត៌មាន ៩៩%", "មើល https://abc.org", "ព័ត៌មាន www.abc.com",
                     "ព័ត៌មាន abc.com", "ព័ត៌មាន @bot", "ព័ត៌មាន #Ad", "ព័ត៌មាន <b>"]:
            self.item.update(lead=lead, lead_quote=self.row["summary"])
            agent.run(self.path, True)
        self.send.assert_not_called()

    def test_source_and_scope(self):
        for fields in [dict(title='Cambodia discusses trade and technology'), dict(title='Football results in Cambodia'), dict(url='https://bbc.com.bad/a'),
                       dict(source='Unknown'), dict(source='Google News Technology',
                       publisher='Spam',url='https://news.google.com/a')]:
            self.feed.return_value = ([dict(self.row, **fields)], False)
            agent.run(self.path, True)
        self.model.assert_not_called()
        self.send.assert_not_called()

    def test_local(self):
        self.row.update(source="Google News Cambodia", publisher="Khmer Times",
                        title="Cambodia launches new AI software", url="https://news.google.com/rss/article")
        self.item.update(lead="ព័ត៌មានបន្ថែម។")
        agent.run(self.path, True)
        text = self.send.call_args.args[0]
        self.assertNotIn("ព័ត៌មានបន្ថែម", text)
        self.assertIn("#CambodiaTech", text)
        self.assertIn("Khmer Times", text)
        self.assertNotIn("Google News", text)

    def test_command(self):
        self.add_answer()
        with patch.object(radar_bot, "collect", self.feed), patch.object(radar_bot, "utc_now", self.clock):
            self.assertIsNone(radar_bot.report('cambodia', True))
            self.assertIn(self.item['title'], radar_bot.report('tech', True)['text'])

    def test_repeated_url_keeps_its_own_date_photo_and_excerpt(self):
        entries = [f"""<item><title>Update {day}</title><link>https://www.bbc.com/a</link>
            <published>2026-12-{day}T12:00:00Z</published><description>Report {day}</description>
            <thumbnail url="https://ichef.bbci.co.uk/{day}.jpg"/></item>""" for day in (21, 22)]
        rows = agent.dated_feed(("<rss>" + "".join(entries) + "</rss>").encode(), "BBC Technology")
        self.assertEqual(len(rows), 2)
        for day, row in zip((21, 22), rows):
            self.assertEqual(row["published"].day, day)
            self.assertEqual(row["photo"], f"https://ichef.bbci.co.uk/{day}.jpg")
            self.assertEqual(row["summary"], f"Report {day}")

    def test_original_date(self):
        raw = b'<rss><item><title>AI news</title><link>https://www.bbc.com/a</link><updated>2026-12-23T11:00:00Z</updated></item></rss>'
        self.assertEqual(agent.dated_feed(raw, "BBC Technology"), [])
        raw = raw.replace(b'</item>', b'<published>2026-12-21T20:00:00Z</published></item>')
        row = agent.dated_feed(raw, 'BBC Technology')[0]
        self.assertEqual(row['published'].day, 21)
        self.assertIn('២២ ធ្នូ ២០២៦', agent.render(dict(row, category=agent.GLOBAL), self.item))


    def test_evidence_for_extra_text(self):
        row = dict(self.row, category="Technology")
        lead = "កម្មវិធីនេះអាចប្រើបានហើយ។"
        self.item.update(lead=lead, lead_quote="", points=["គ្មានប្រភព"], impact="គ្មានប្រភព")
        self.assertNotIn(lead, agent.render(row, self.item))
        self.item.update(lead_quote=row["summary"])
        self.assertIn(lead, agent.render(row, self.item))
        self.assertNotIn("គ្មានប្រភព", agent.render(row, self.item))
        row["title"] = "AI software lawsuit"
        self.item.update(title="ការស៊ើបអង្កេតលើកម្មវិធី AI")
        self.assertIsNone(agent.render(row, self.item))
        self.item.update(title="ពាក្យបណ្ដឹងទាក់ទងនឹងកម្មវិធី AI")
        self.assertNotIn(lead, agent.render(row, self.item))

    def test_media_literacy(self):
        row = dict(self.row, title="Media literacy amid AI scams", category="Cambodia")
        self.assertIsNone(agent.render(row, self.item))
        self.item.update(title="កម្ពុជាលើកកម្ពស់អក្ខរកម្មប្រព័ន្ធផ្សព្វផ្សាយដើម្បីទប់ស្កាត់ការឆបោក")
        self.assertTrue(agent.render(row, self.item))

    def test_editorial_corrections(self):
        for (source, headline), title in agent.REVIEWED_TITLES.items():
            row = dict(self.row, title=headline, category="Technology", source=source)
            self.assertIn(title, agent.render(row, self.item))
            row.update(source="GitHub Blog")
            self.assertNotIn(title, agent.render(row, self.item) or "")


class ScheduledDraftTests(unittest.TestCase):
    def setUp(self):
        from src.agent import scheduled_reviews
        self.deliver = scheduled_reviews.deliver
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'seen.json'
        self.enterContext(patch.dict(os.environ, RADAR_BOT_TOKEN='dedicated', TELEGRAM_CHAT_ID='123',
                                    TELEGRAM_BOT_TOKEN='legacy'))
        self.row = dict(title='AI software launches', source='BBC Technology',
                        url='https://www.bbc.com/a', published=agent.utc_now(),
                        summary='The new AI software is available now.', photo='https://ichef.bbci.co.uk/a.jpg')
        self.enterContext(patch.object(agent, 'collect', return_value=([self.row], False)))
        self.verdict = dict(id='S1', title='កម្មវិធីបញ្ញាសិប្បនិម្មិតថ្មី',
                            lead='កម្មវិធីថ្មីនេះអាចប្រើបានហើយ។', lead_quote=self.row['summary'], impact='', points=[], approved=True)
        self.model = self.enterContext(patch.object(agent, 'model', return_value=[self.verdict]))
        self.api = self.enterContext(patch.object(radar_bot, 'telegram', side_effect=self.reply))

    def reply(self, token, method, **kw):
        self.assertEqual(token, 'dedicated')
        if method == 'getMe':
            return {'id': 45}
        self.assertEqual(kw['chat_id'], 123)
        if method == 'sendPhoto':
            return dict(message_id=10, caption=kw['caption'],
                        photo=[dict(file_id='abc', file_unique_id='photo')])
        if method == 'editMessageReplyMarkup':
            return True
        raise AssertionError(method)

    def test_scheduled_review_requires_owner(self):
        self.deliver(self.path)
        self.assertEqual([c.args[0] for c in self.model.call_args_list], [agent.WRITE, agent.REVIEW])
        self.assertEqual([c.args[1] for c in self.api.call_args_list],
                         ['getMe','sendPhoto','editMessageReplyMarkup'])
        button = self.api.call_args.kwargs['reply_markup']['inline_keyboard'][1][0]
        self.assertIn('@agenttexh', button['text'])
        self.assertTrue(button['callback_data'].startswith('publish:'))
        self.assertTrue(self.path.exists())
        self.deliver(self.path)
        self.assertEqual(self.model.call_count, 2)

    def test_negative_or_conflicting_review_sends_nothing(self):
        rejected = dict(self.verdict, approved=False)
        for verdicts in ([rejected], [rejected, self.verdict], [dict(self.verdict, approved='true')]):
            self.path.unlink(missing_ok=True)
            self.model.side_effect = [[self.verdict], verdicts]
            self.deliver(self.path)
        self.assertTrue(all(c.args[1]=='getMe' for c in self.api.call_args_list))
        self.assertNotIn('last', agent.load_state(self.path))

    def test_no_token_fallback(self):
        for token in ('', 'legacy'):
            os.environ['RADAR_BOT_TOKEN'] = token
            with self.assertRaises(ValueError):
                self.deliver(self.path)
        self.api.assert_not_called()

    def test_partial_batch_remembers_only_delivered_draft(self):
        rows = [dict(self.row, id=str(i), text='ព័ត៌មាន', title=f'AI {i}') for i in range(2)]
        with patch.object(agent, 'edit', return_value=rows), patch.object(
                radar_bot.Bot, 'review', side_effect=[None, RuntimeError('failed')]):
            with self.assertRaises(RuntimeError):
                self.deliver(self.path)
        history = agent.load_state(self.path)
        self.assertIn('0', history)
        self.assertNotIn('1', history)

    def test_fresh_delivery_after_five_minutes(self):
        now = self.row['published']
        with patch.object(agent, 'utc_now', return_value=now) as clock:
            self.assertEqual(self.deliver(self.path), 1)
            clock.return_value += timedelta(minutes=5)
            self.row.update(url='https://www.bbc.com/b',title='New AI chip announced',
                            published=clock.return_value)
            self.assertEqual(self.deliver(self.path), 1)
            clock.return_value += timedelta(minutes=5)
            self.assertEqual(self.deliver(self.path), 0)

    def test_gap_and_stale_boundary(self):
        now = agent.utc_now()
        agent.save_state(self.path, {"last-linked-brief":now.isoformat(),
                                     "last":(now-timedelta(hours=4)).isoformat()}, now)
        self.row['published'] -= timedelta(hours=13)
        self.assertEqual(self.deliver(self.path), 0)
        self.row['published'] += timedelta(hours=3)
        self.assertEqual(self.deliver(self.path), 1)

    def test_recent_before_catchup(self):
        older = dict(self.row, title='Another AI software update',url='https://www.bbc.com/b',
                     published=self.row['published']-timedelta(hours=6))
        with patch.object(agent, 'collect', return_value=([older,self.row],False)):
            self.deliver(self.path)
        self.assertEqual(len(self.model.call_args_list[0].args[1]),1)

    def test_rejected_shortlist_cache(self):
        self.model.return_value = []
        self.deliver(self.path)
        self.deliver(self.path)
        self.assertEqual(self.model.call_count, 1)
        self.row.update(title='New AI chip announced')
        self.deliver(self.path)
        self.assertEqual(self.model.call_count, 2)

    def test_no_headline_only_draft(self):
        self.verdict.update(lead='', lead_quote='')
        self.assertEqual(self.deliver(self.path),0)
        self.assertTrue(all(c.args[1]=='getMe' for c in self.api.call_args_list))

    def test_evidence_for_brief_points(self):
        row = dict(self.row,category=agent.GLOBAL)
        row['summary'] += ' A pilot program will begin in Phnom Penh.'
        self.verdict.update(points=[
            {'text':'គម្រោងសាកល្បងនឹងចាប់ផ្ដើមនៅភ្នំពេញ។','quote':'A pilot program will begin in Phnom Penh.'},
            {'text':'ចំណុចមិនពិត','quote':'This is an invented statement.'}])
        text = agent.render(row,self.verdict)
        self.assertIn('ចំណុចសំខាន់ៗ',text)
        self.assertIn('ភ្នំពេញ',text)
        self.assertNotIn('ចំណុចមិនពិត',text)

    def test_direct_source_only(self):
        for url in ['https://bbc.com.example.com/a', 'https://user@bbc.com/a',
                    'http://bbc.com/a','https://news.google.com/rss/articles/a',
                    'https://www.bbc.com/', 'https://www.bbc.com:8443/a']:
            self.assertFalse(agent.trusted_link(url))
        self.assertFalse(agent.trusted_link('https://www.bbc.com/a','WIRED'))

    def test_article_paragraphs(self):
        parser = agent.ArticleText()
        paragraph = 'This text is part of the main news article on technology.'
        parser.feed('<article><script>bad</script><p>'+paragraph+'</p><aside><p>'+paragraph+'</p></aside></article>')
        self.assertEqual(parser.paragraphs,[paragraph])

    def test_repeated_headline_is_not_a_brief(self):
        self.verdict['lead'] = self.verdict['title'] + '។'
        self.assertEqual(self.deliver(self.path), 0)
        self.assertTrue(all(call.args[1] == 'getMe' for call in self.api.call_args_list))

    def test_auto_brief_without_command(self):
        now = agent.utc_now()
        agent.save_state(self.path, {'last':(now-timedelta(minutes=12)).isoformat()}, now)
        self.row['published'] = now-timedelta(hours=18)
        self.assertEqual(self.deliver(self.path),1)
        keyboard = self.api.call_args.kwargs['reply_markup']['inline_keyboard']
        self.assertEqual( keyboard[0][0]['url'], self.row['url'])
        self.assertIn('@agenttexh',keyboard[1][0]['text'])
        self.assertIn('last-linked-brief',agent.load_state(self.path))
        self.assertTrue(all(c.kwargs.get('chat_id',123)==123 for c in self.api.call_args_list))

    def test_auto_brief_excludes_stale_news(self):
        self.row['published'] -= timedelta(hours=25)
        self.assertEqual(self.deliver(self.path),0)
        self.model.assert_not_called()

    def complete_story(self):
        self.row['summary'] += ' The app supports Khmer. It works without an internet connection.'
        self.verdict.update(points=[dict(text='កម្មវិធីនេះគាំទ្រភាសាខ្មែរ។', quote='P2')],
                            question='តើត្រូវភ្ជាប់អ៊ីនធឺណិតដើម្បីប្រើកម្មវិធីនេះទេ?',
                            answer='អ្នកអាចប្រើកម្មវិធីនេះដោយមិនចាំបាច់ភ្ជាប់អ៊ីនធឺណិត។',
                            answer_quote='P3')

    def test_fragments_of_one_sentence_cannot_support_a_full_story(self):
        self.complete_story()
        self.row["summary"] = "The new AI software is available now."
        self.verdict["points"][0]["quote"] = "The new AI software"
        self.verdict["answer_quote"] = "AI software is available now."
        row = dict(self.row, category=agent.GLOBAL)
        self.assertIsNone(agent.render(row, self.verdict, brief=True, full=True))

    def test_incomplete_public_brief(self):
        self.complete_story()
        for change in (dict(answer=''), dict(answer_quote='P2'), dict(answer_quote='P9'),
                       dict(points=[]), dict(answer='អាចប្រើបាន ៣ ថ្ងៃ។')):
            item = agent.resolve_quotes(dict(self.verdict, **change),agent.passages(self.row['summary']))
            self.assertIsNone(agent.render(dict(self.row,category=agent.GLOBAL),item,brief=True,full=True))

    def test_khmer_repetition_mark(self):
        self.assertTrue(agent.khmer_prose('ម៉ូដែល AI អាចធ្វើកិច្ចការសំខាន់ៗមួយចំនួនបាន។'))

    def test_english_names(self):
        row = dict(self.row,category=agent.GLOBAL,title='Sam Altman discusses ChatGPT')
        self.assertIsNone(agent.render(row, dict(self.verdict,title='សាម អាល់តម៉ែន ថ្លែងអំពី ChatGPT')))
        self.assertIn('Sam Altman',agent.render(row,dict(self.verdict,title='Sam Altman ថ្លែងអំពីការប្រើប្រាស់ ChatGPT')))

    def test_us_abbreviation_keeps_subject_and_action_together(self):
        sentence = 'Sam Altman asked the U.S. government to create an agency.'
        self.assertEqual(agent.passages(sentence), {'P1': sentence})

    def test_wordpress_article(self):
        parser = agent.ArticleText()
        body = 'This is a complete article paragraph from a technology publisher.'
        parser.feed('<div class="entry-content wp-block-post-content"><div></div><p>'+body+'</p></div><p>'+body+'</p>')
        self.assertEqual(parser.paragraphs,[body])

    def test_one_article_across_two_regions(self):
        other = dict(self.row, title="AI software launches in Cambodia")
        rows = agent.shortlist([self.row, other], {}, agent.utc_now(), agent.WINDOW, direct=True)
        self.assertEqual([row["url"] for row in rows], [self.row["url"]])

    def test_ambiguous_send_is_never_replayed_or_confirmed(self):
        self.complete_story()
        admin = dict(status="administrator", can_post_messages=True)
        for result in (None, {}, dict(message_id=0), dict(message_id=1, chat=dict(type="channel", username="other")),
                       RuntimeError("sendPhoto unavailable")):
            with self.subTest(result=result), patch.object(radar_bot.logging, "info") as logs:
                self.path.unlink(missing_ok=True)
                self.api.reset_mock()
                self.api.side_effect = [dict(id=45), admin, result, dict(id=45)]
                with self.assertRaisesRegex(RuntimeError, "sendPhoto unavailable"):
                    self.deliver(self.path, publish=True)
                self.assertEqual(self.deliver(self.path, publish=True), 0)
                self.assertEqual([call.args[1] for call in self.api.call_args_list],
                                 ["getMe", "getChatMember", "sendPhoto", "getMe"])
                self.assertFalse(any("Channel post confirmed" in call.args[0] for call in logs.call_args_list))

    def test_uncertain_morning_records_stories_without_confirmation(self):
        self.complete_story()
        now = datetime(2026, 12, 24, 0, 5, tzinfo=timezone.utc)
        self.row["published"] = now - timedelta(hours=8)
        self.api.side_effect = [dict(id=45), dict(status="administrator", can_post_messages=True),
                                None, dict(id=45)]
        with patch.object(agent, "utc_now", return_value=now):
            with self.assertRaisesRegex(RuntimeError, "sendPhoto unavailable"):
                self.deliver(self.path, publish=True)
            self.assertEqual(self.deliver(self.path, publish=True), 0)
        self.assertIn(agent.headline(self.row), agent.load_state(self.path))

    def test_indirect_exploitation_claims_are_not_critical(self):
        advice = "Users should update their devices immediately."
        for quote in ("Experts doubt the vulnerability is actively exploited.",
                      "Researchers haven’t confirmed the vulnerability is actively exploited.",
                      "Reports that the vulnerability is actively exploited are incorrect."):
            item = dict(kind="CRITICAL", kind_quote=quote, impact_quote=advice)
            self.assertEqual(agent.story_kind(dict(summary=quote + " " + advice), item,
                                              "សូមធ្វើបច្ចុប្បន្នភាពកម្មវិធី។"), "WARNING")

    def test_first_review_can_fix_source_errors_without_an_extra_call(self):
        self.complete_story()
        for invalid, reason in [(dict(self.verdict, names=['Unknown']), 'names'),
                                (dict(self.verdict, lead='កម្មវិធីនេះចេញនៅឆ្នាំ ២០២៧។'), 'lead_quote')]:
            with self.subTest(reason=reason), patch.object(radar_bot.Bot, 'publish') as publish:
                self.path.unlink(missing_ok=True)
                self.model.reset_mock()
                self.model.side_effect = [[invalid], [self.verdict]]
                self.deliver(self.path, publish=True)
                self.assertEqual(self.model.call_count, 2)
                feedback = self.model.call_args.args[1][0]['evidence']
                self.assertTrue(feedback['correction_required'])
                self.assertIn(reason, feedback['validation_errors'][0])
                publish.assert_called_once()
                self.assertIn(self.verdict['lead'], publish.call_args.args[0])

    def test_name_feedback_distinguishes_source_from_final_copy(self):
        self.complete_story()
        row = dict(self.row, category=agent.GLOBAL)
        for name, missing in [('UnlistedName', 'source'), ('software', 'final copy')]:
            issues = []
            item = agent.resolve_quotes(dict(self.verdict, names=[name]), agent.passages(row['summary']))
            result = agent.render(row, item, brief=True, full=True, issues=issues)
            self.assertIsNone(result)
            self.assertIn(f'names[0] absent from {missing}', issues[0])
            self.assertNotIn(name, issues[0])

    def test_workflow_keeps_openrouter_key_out_of_auto_preview(self):
        workflow = Path(__file__).resolve().parents[1] / '.github/workflows/private-trends.yml'
        preview, delivery = workflow.read_text().split('  deliver:', 1)
        self.assertIn('src.harness run private_trends', preview)
        self.assertNotIn('secrets.OPENROUTER_API_KEY', preview)
        self.assertIn('secrets.OPENROUTER_API_KEY', delivery)

    def test_correction_http_error_reports_only_status_and_blocks_delivery(self):
        from urllib.error import HTTPError
        self.complete_story()
        invalid = dict(self.verdict, names=['Unknown'])
        error = HTTPError('https://example.org/sensitive', 402, 'sensitive', {}, None)
        self.model.side_effect = [[self.verdict], [invalid], error]
        with self.assertLogs(level='ERROR') as logs, self.assertRaisesRegex(RuntimeError, 'Khmer review failed'):
            self.deliver(self.path, publish=True)
        self.assertIn('OpenRouter HTTP 402', logs.output[0])
        self.assertIn('API key spending limit', logs.output[0])
        self.assertEqual(self.model.call_count, 3)
        self.assertNotIn('sensitive', str(logs.output))
        self.assertFalse(self.path.exists())
        self.assertEqual([call.args[1] for call in self.api.call_args_list], ['getMe'])

    def test_preview_corrects_unsupported_lead_without_sending_or_saving(self):
        self.complete_story()
        bad = dict(self.verdict, lead='កម្មវិធីនេះចេញនៅឆ្នាំ ២០២៧។')
        self.model.side_effect = [[bad], [bad], [self.verdict]]
        with patch.dict(os.environ, OPENROUTER_API_KEY='test'), patch('sys.stdout', new_callable=io.StringIO) as output:
            agent.run(self.path)
        self.assertIn(self.verdict['lead'], output.getvalue())
        self.assertNotIn('២០២៧', output.getvalue())
        correction = self.model.call_args.args[1][0]['evidence']
        self.assertIn('lead_quote', correction['validation_errors'][0])
        self.api.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_two_rejections_get_separate_feedback_and_one_confirmed_post(self):
        self.complete_story()
        other = dict(self.row, title='New Android phone released', url='https://www.bbc.com/b')
        first = dict(self.verdict, lead='កម្មវិធីនេះចេញនៅឆ្នាំ ២០២៧។')
        second = dict(self.verdict, id='S2', answer_quote='P2')
        self.model.side_effect = [[first, second], [first, second], [self.verdict, second]]
        self.api.side_effect = [
            dict(id=45), dict(status='administrator', can_post_messages=True),
            dict(message_id=987, chat=dict(type='channel', username='agenttexh'), photo=[{}]),
            dict(message_id=988, chat=dict(type='private', id=123)),
        ]
        with patch.object(agent, 'shortlist', return_value=[dict(self.row, category=agent.GLOBAL, id='a'),
                                                            dict(other, category=agent.GLOBAL, id='b')]), self.assertLogs(level='INFO') as logs:
            with patch.object(agent, 'morning_brief'):
                self.assertEqual(self.deliver(self.path, publish=True), 1)
        feedback = [item['evidence']['validation_errors'] for item in self.model.call_args.args[1]]
        self.assertIn('lead_quote', feedback[0][0])
        self.assertIn('answer_quote', feedback[1][0])
        confirmations = [line for line in logs.output if 'Channel post confirmed' in line]
        self.assertEqual(len(confirmations), 1)
        self.assertIn('channel=@agenttexh permalink=https://t.me/agenttexh/987', confirmations[0])
        self.assertEqual(self.api.call_args_list[2].kwargs['chat_id'], '@agenttexh')

    def test_scheduled_correction_delivers_once_after_source_checks(self):
        self.complete_story()
        invalid = dict(self.verdict, lead='កម្មវិធីថ្មីនេះអាចប្រើបាននៅឆ្នាំ ២០២៧។')
        self.model.side_effect = [[invalid], [invalid], [self.verdict]]
        with patch.object(radar_bot.Bot, 'publish') as publish:
            self.deliver(self.path, publish=True)
            self.deliver(self.path, publish=True)
        publish.assert_called_once()
        self.assertIn(self.verdict['lead'], publish.call_args.args[0])
        self.assertNotIn('២០២៧', publish.call_args.args[0])
        self.assertEqual([c.args[0] for c in self.model.call_args_list],
                         [agent.WRITE, agent.REVIEW, agent.REVIEW])
        correction = self.model.call_args.args[1][0]
        self.assertTrue(correction['evidence']['correction_required'])
        self.assertNotIn('approved', correction['draft'])

    def test_scheduled_correction_stops_and_caches_bad_batch(self):
        self.complete_story()
        self.verdict['lead'] += ' ២០២៧'
        with patch.object(radar_bot.Bot, 'publish') as publish:
            self.deliver(self.path, publish=True)
            self.deliver(self.path, publish=True)
        self.assertEqual(self.model.call_count, 3)
        publish.assert_not_called()

    def test_scheduled_correction_requires_fresh_verification(self):
        self.complete_story()
        invalid = dict(self.verdict, lead_quote='P99')
        self.model.side_effect = [[invalid], [invalid], [dict(id='S1', approved=True)],
                                  [self.verdict], [dict(id='S1', approved=False)]]
        with patch.dict(os.environ, RADAR_VERIFY_MODEL='chatgpt'), patch.object(radar_bot.Bot, 'publish') as publish:
            self.deliver(self.path, publish=True)
        self.assertEqual(self.model.call_args.args[0], agent.VERIFY)
        self.assertEqual(self.model.call_count, 5)
        publish.assert_not_called()

    def test_scheduled_insufficient_evidence_and_rejection_skip_correction(self):
        self.deliver(self.path, publish=True)
        self.model.assert_not_called()
        self.complete_story()
        self.verdict['approved'] = False
        self.deliver(self.path, publish=True)
        self.assertEqual(self.model.call_count, 2)
        self.assertTrue(all(c.args[1] == 'getMe' for c in self.api.call_args_list))

    def test_scheduled_publish_after_review(self):
        self.complete_story()
        def api(token, method, **kwargs):
            if method == 'getMe':
                return dict(id=45)
            if method == 'getChatMember':
                return dict(status='administrator',can_post_messages=True)
            if method == 'sendPhoto':
                self.assertIn(self.verdict['question']+'\n'+self.verdict['answer'],kwargs['caption'])
                self.assertEqual(self.model.call_count,2)
                self.assertEqual(kwargs['chat_id'],'@agenttexh')
                self.assertNotIn('reply_markup',kwargs)
                return dict(chat={"type": "channel", "username": "agenttexh"}, message_id=999, photo=[{}])
            if method == 'sendMessage':
                self.assertEqual(kwargs['chat_id'],123)
                self.assertTrue(kwargs['reply_markup']['inline_keyboard'][1][0]['callback_data'].startswith('revise:'))
                return dict(message_id=1000, chat=dict(type="private", id=123))
            raise AssertionError(method)
        self.api.side_effect=api
        self.assertEqual(self.deliver(self.path,publish=True),1)
        self.assertEqual(self.deliver(self.path,publish=True),0)
        self.assertEqual(sum(c.args[1]=='sendPhoto' for c in self.api.call_args_list),1)

    def test_morning_once_with_photo_private_sources_and_no_repost(self):
        self.complete_story()
        now = datetime(2026,12,24,0,5,tzinfo=timezone.utc)
        self.row['published'] = now - timedelta(hours=8)
        def reply(token, method, **kw):
            if method == 'getMe':
                return {'id':45}
            if method == 'getChatMember':
                return dict(status='administrator',can_post_messages=True)
            if method == 'sendPhoto':
                self.assertEqual(kw['chat_id'], '@agenttexh')
                self.assertEqual(kw['photo'], self.row['photo'])
                self.assertIn('Top Tech Morning Brief',kw['caption'])
                self.assertIn('BBC Technology',kw['caption'])
                self.assertNotIn('https:',kw['caption'])
                return dict(chat={"type": "channel", "username": "agenttexh"}, message_id=11,photo=[{}])
            self.assertEqual(method,'sendMessage')
            self.assertEqual(kw['chat_id'],123)
            self.assertEqual(kw['reply_markup']['inline_keyboard'][0][0]['url'],self.row['url'])
            return dict(message_id=12, chat=dict(type="private", id=123))
        self.api.side_effect=reply
        with patch.object(agent,'utc_now',return_value=now):
            self.assertEqual(self.deliver(self.path,publish=True),1)
            self.assertEqual(self.deliver(self.path,publish=True),0)
        self.assertIn('morning:2026-12-24',agent.load_state(self.path))
        self.assertEqual(sum(c.args[1]=='sendPhoto' for c in self.api.call_args_list),1)

    def test_morning_time_and_security_exclusions(self):
        self.complete_story()
        now = datetime(2026,12,24,0,0,tzinfo=timezone.utc)
        self.row['published'] = now - timedelta(hours=7)
        self.verdict.update(kind='WARNING',kind_quote='P1')
        for delta in (-1, 300, 0):
            with patch.object(agent,'utc_now',return_value=now+timedelta(minutes=delta)):
                self.assertEqual(self.deliver(self.path,publish=True),0)
        self.assertEqual(self.model.call_count,2)
        self.assertNotIn('morning:2026-12-24',agent.load_state(self.path))

    def test_label_evidence(self):
        active = 'The vulnerability is being actively exploited.'
        action = 'Users should update their devices immediately.'
        high = 'This is a high-severity vulnerability.'
        negated = 'There is no evidence the vulnerability is actively exploited.'
        row = dict(summary=' '.join([active,action,high,negated]))
        def label(kind, quote, advice=action):
            return agent.story_kind(row,dict(kind=kind,kind_quote=quote,impact_quote=advice),
                                    'សូមធ្វើបច្ចុប្បន្នភាពកម្មវិធី។')
        self.assertEqual(label('CRITICAL',active),'CRITICAL')
        self.assertEqual(label('CRITICAL',negated),'WARNING')
        self.assertEqual(label('CRITICAL',active,high),'WARNING')
        self.assertEqual(label('CRITICAL','Unrelated evidence.'),'NEWS')
        self.assertEqual(label('HIGH',high),'HIGH')
        self.assertEqual(label('HIGH',active),'WARNING')
        self.assertEqual(label('WARNING',high),'WARNING')
        self.assertEqual(label('GOOD',action),'GOOD')

    def test_foss_thumbnail(self):
        xml = b"""<rss xmlns:media="http://search.yahoo.com/mrss/"><channel><item>
        <title>Open Source Android Apps for 2027</title>
        <link>https://feed.itsfoss.com/link/24361/17575557/best-foss-android-apps-2026-27</link>
        <pubDate>Wed, 23 Dec 2026 19:18:36 +0530</pubDate>
        <media:content url="https://itsfoss.com/content/images/android.png"/>
        </item></channel></rss>"""
        row, = agent.dated_feed(xml,"It's FOSS")
        self.assertEqual(row['photo'],'https://itsfoss.com/content/images/android.png')
        self.assertEqual(row['url'],'https://itsfoss.com/best-foss-android-apps-2026-27')
        self.assertFalse(agent.dated_feed(xml.replace(b'feed.itsfoss.com',b'example.com'),"It's FOSS"))

    def test_scheduled_public_skips_old_and_rejected(self):
        now = datetime(2026,12,24,8,0,tzinfo=timezone.utc)
        self.enterContext(patch.object(agent, 'utc_now', return_value=now))
        self.row['published'] = now
        self.row['published'] -= timedelta(hours=4)
        self.assertEqual(self.deliver(self.path,publish=True),0)
        self.model.assert_not_called()
        self.row['published'] += timedelta(hours=4)
        self.verdict.update(approved=False)
        self.assertEqual(self.deliver(self.path,publish=True),0)
        self.assertTrue(all(c.args[1]=='getMe' for c in self.api.call_args_list))

    def test_impact_requires_source(self):
        self.row['summary'] += ' Online service was restored after the outage.'
        item=dict(self.verdict,impact='សេវាអនឡាញដំណើរការឡើងវិញហើយ។',
                  impact_quote='Online service was restored after the outage.', question='តើអ្នកយល់យ៉ាងណាដែរ?')
        row=dict(self.row, category=agent.GLOBAL,title='AI cybersecurity update')
        text=agent.render(row,item,brief=True)
        self.assertIn('💡',text)
        self.assertNotIn('💬',text)
        self.assertIn('#CyberSecurity',text)
        self.assertNotIn('💡',agent.render(row,dict(item,impact_quote='unsupported'),brief=True))
        self.assertIsNone(agent.render(row,dict(item,title='សុវត្ថិភាពខ្ពស់បំផុត'),brief=True))

    def test_invalid_response_entries_do_not_publish(self):
        self.model.return_value = [None, {}, {"draft":self.verdict}]
        self.assertEqual(self.deliver(self.path,publish=True),0)
        self.assertTrue(all(c.args[1]=='getMe' for c in self.api.call_args_list))

    def test_only_local_evidence_labels_resolve(self):
        self.verdict.update(lead_quote='P1')
        self.assertEqual(self.deliver(self.path),1)
        self.assertEqual(agent.resolve_quotes(dict(lead_quote='P1'), {'P1':'local'})['lead_quote'],'local')
        self.assertEqual(agent.resolve_quotes(dict(lead_quote='P1'), {})['lead_quote'],'P1')

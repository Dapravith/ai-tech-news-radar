"""Private Telegram commands and explicit, single-use channel approvals."""
import hashlib
import hmac
import json
import logging
import os
import re
import time
from datetime import timedelta

from src.harness.trace import count as record_count
from src.api.media import telegram, private_photo, fits_caption, bold_sections, PhotoRejected

from src.agent.lessons import add_lesson, load_lessons, remove_lesson
from src.agent.private_trends import collect, edit, shortlist, trusted_link
from src.agent.trending_radar import utc_now

CHANNEL = "@agenttexh"
TTL = 1800
COMMAND_TTL = 6 * 3600
COMMANDS = {
    "news": "Top technology news",
    "tech": "Technology",
    "cambodia": "Cambodian technology",
    "post": "Optional manual draft",
    "edit": "Reply to a publication receipt with /edit and your corrections",
    "remember": "Save a lesson for future AI prompts (/remember <lesson>)",
    "lessons": "List saved lessons",
    "forget": "Remove a saved lesson by ID (/forget L1)",
    "status": "Check channel permissions",
    "help": "Show available commands",
}
HELP = "\n".join(f"/{k} — {v}" for k, v in COMMANDS.items())
HELP += "\n/post tech or /post cambodia • Approval expires in 30 minutes."


def report(topic, draft):
    articles, _ = collect()
    rows = shortlist(articles, {}, utc_now(), timedelta(days=1), topic, direct=draft)
    stories = edit(rows, brief=draft, full=draft)
    if not stories:
        return None
    if draft:
        return next((r for r in stories if r.get("photo") and fits_caption(r["text"])), stories[0])
    return stories[:2]


HELP += "\nReply to a private channel receipt with /edit and correction notes to update that post."
HELP += "\nReply to a text draft with your own photo to preview it before approval."


class Bot:
    def __init__(self, token, owner):
        if not token or not re.fullmatch("[1-9][0-9]*", owner):
            raise ValueError("Set RADAR_BOT_TOKEN and positive TELEGRAM_CHAT_ID")
        self.owner = int(owner)
        self.token = token
        self.drafts = 0
        self.receipt_failed = False
        self.identity = self.api("getMe")

    def api(self, method, **args):
        return telegram(self.token, method, **args)

    def send_public(self, method, **args):
        result = self.api(method, chat_id=CHANNEL, **args)
        message_id = result.get("message_id") if isinstance(result, dict) else None
        chat = result.get("chat") if isinstance(result, dict) else None
        if (type(message_id) is not int or message_id <= 0 or not isinstance(chat, dict)
                or chat.get("type") != "channel"
                or (method == "sendPhoto" and not result.get("photo"))
                or str(chat.get("username", "")).casefold() != CHANNEL[1:].casefold()):
            raise RuntimeError(f"{method} unavailable")
        return result

    def can_post(self):
        try:
            member = self.api("getChatMember", chat_id=CHANNEL, user_id=self.identity["id"])
            return member.get("status") == "administrator" and member.get("can_post_messages") is True
        except RuntimeError:
            return False

    def private(self, text, **args):
        sent = self.api("sendMessage", chat_id=self.owner, text=text,
                        link_preview_options={"is_disabled": True}, **args)
        mid = sent.get("message_id") if isinstance(sent, dict) else None
        chat = sent.get("chat") if isinstance(sent, dict) else None
        if (type(mid) is not int or mid <= 0 or not isinstance(chat, dict)
                or chat.get("type") != "private" or chat.get("id") != self.owner):
            raise RuntimeError("sendMessage unavailable")
        return sent

    def correction_key(self, post_id, photo, url, text):
        payload = json.dumps([CHANNEL, self.owner, post_id, photo, url, text]).encode()
        mac = hmac.new(self.token.encode(), payload, hashlib.sha256).hexdigest()[:32]
        return f"revise:{post_id}:{int(photo)}:{mac}"

    def receipt(self, post_id, photo, url, text):
        # Keep article and correction links in the owner's chat only.
        keyboard = [
            [dict(text="📰 អានអត្ថបទដើម", url=url),
             dict(text="📣 មើលការផ្សាយ", url=f"https://t.me/{CHANNEL[1:]}/{post_id}")],
            [dict(text="✏️ ពិនិត្យ និងកែសម្រួលឡើងវិញ",
                  callback_data=self.correction_key(post_id, photo, url, text))],
        ]
        self.private(text, entities=bold_sections(text), reply_markup={"inline_keyboard": keyboard})

    def morning(self, text, picks):
        if not picks or not all(trusted_link(r['url'], r['source']) for r in picks):
            raise RuntimeError("Missing trusted morning sources")
        # Only a single-story edition has an unambiguous cover photo.
        photo = picks[0].get('photo') if len(picks) == 1 else None
        sent = self.send_channel(text, photo)
        buttons = [[dict(text=r['source'], url=r['url'])] for r in picks]
        buttons.append([dict(text="📣 មើលការផ្សាយ", url=f"https://t.me/{CHANNEL[1:]}/{sent['message_id']}")])
        try:
            self.private(text, entities=bold_sections(text), reply_markup={"inline_keyboard": buttons})
        except RuntimeError:
            self.receipt_failed = True
            logging.error("Morning brief accepted but owner receipt failed")

    def send_channel(self, text, photo):
        """Send a reviewed scheduled item once. Never retry after an ambiguous response."""
        if not self.can_post():
            raise RuntimeError("Untrusted article or missing posting permission")
        sent = None
        if photo and fits_caption(text):
            try:
                sent = self.send_public("sendPhoto", photo=photo, caption=text,
                                caption_entities=bold_sections(text))
            except PhotoRejected:
                logging.warning("Telegram rejected the article image, sending text only")
        if sent is None:
            sent = self.send_public("sendMessage", text=text, entities=bold_sections(text),
                            link_preview_options={"is_disabled": True})
        self.drafts += 1
        record_count("posts")
        logging.info("Channel post confirmed, channel=%s permalink=https://t.me/%s/%d photo=%s",
                     CHANNEL, CHANNEL[1:], sent["message_id"], bool(sent.get("photo")))
        return sent

    def publish(self, text, photo, url):
        if not trusted_link(url):
            raise RuntimeError("Untrusted article")
        sent = self.send_channel(text, photo)
        try:
            self.receipt(sent["message_id"], bool(sent.get("photo")), url, text)
        except RuntimeError:
            # A failed private notification cannot undo the public post.
            self.receipt_failed = True
            logging.error("Channel accepted post but private correction controls failed")

    def revise(self, original, action, note):
        url = self.source_url(original)
        previous = original.get("text", "")
        match = re.fullmatch(r"revise:([1-9][0-9]{0,15}):([01]):[0-9a-f]{32}", action)
        if not (url and previous and match and original.get("from", {}).get("id") == self.identity["id"]):
            return
        post_id, photo = int(match[1]), match[2] == "1"
        expected = self.correction_key(post_id, photo, url, previous)
        if not hmac.compare_digest(expected, action):
            return
        self.private("កំពុងផ្ទៀងផ្ទាត់អត្ថបទដើម និងពិនិត្យការបកប្រែឡើងវិញ។")
        try:
            articles, _ = collect()
            rows = shortlist([a for a in articles if a.get("url") == url], {}, utc_now(),
                             timedelta(hours=36), direct=True)
            result = edit(rows, brief=True, full=True, revision=(note, previous)) if rows else []
        except Exception:
            result = []
        if not result or result[0]["url"] != url:
            return self.private("មិនអាចផ្ទៀងផ្ទាត់ប្រភពដើមបានទេ។ អត្ថបទនៅដដែល។")
        text = result[0]["text"]
        if text == previous:
            return self.private("គ្មានការកែប្រែទេ។")
        if photo and not fits_caption(text):
            return self.private("អត្ថបទថ្មីវែងពេកសម្រាប់រូបភាព។ អត្ថបទនៅដដែល។")
        # Consume this signed receipt before mutating the original channel post.
        self.api("editMessageReplyMarkup", chat_id=self.owner, message_id=original["message_id"],
                 reply_markup={"inline_keyboard": []})
        try:
            if photo:
                self.api("editMessageCaption", chat_id=CHANNEL, message_id=post_id,
                         caption=text, caption_entities=bold_sections(text))
            else:
                self.api("editMessageText", chat_id=CHANNEL, message_id=post_id, text=text,
                         entities=bold_sections(text), link_preview_options={"is_disabled": True})
        except RuntimeError:
            return self.private(f"Check the original post before retrying https://t.me/{CHANNEL[1:]}/{post_id}")
        self.receipt(post_id, photo, url, text)

    def signature(self, mid, text, photo_id, url):
        fields = ["khmer-tech-v2", CHANNEL, self.owner, mid, text, url]
        if photo_id:
            fields.append(photo_id)
        payload = json.dumps(fields, ensure_ascii=False).encode()
        return "publish:" + hmac.new(self.token.encode(), payload, hashlib.sha256).hexdigest()[:32]

    def review(self, text, photo, url):
        if not trusted_link(url):
            raise ValueError("Missing trusted publisher article")
        # Bind approval to Telegram's returned text and message ID, never regenerated content.
        sent = private_photo(self.api, self.owner, photo, text) or self.private(text, entities=bold_sections(text))
        media = sent.get("photo")
        key = media[-1]["file_unique_id"] if media else None
        caption = sent["caption"] if media else sent["text"]
        mid = sent["message_id"]
        button = dict(text=f"អនុម័ត → {CHANNEL} (៣០ នាទី)",
                      callback_data=self.signature(mid, caption, key, url))
        try:
            self.api("editMessageReplyMarkup", chat_id=self.owner, message_id=mid,
                     reply_markup={"inline_keyboard": [
                         [dict(text="📰 អានអត្ថបទដើម", url=url)], [button]]})
        except RuntimeError:
            self.private("មិនអាចភ្ជាប់ប៊ូតុងអនុម័តបានទេ។ សូមផ្ញើ /post ម្ដងទៀត។")
            raise
        self.drafts += 1
        logging.info("Private draft delivered with approval button, photo=%s", bool(media))

    @staticmethod
    def source_url(msg):
        rows = (msg.get("reply_markup") or {}).get("inline_keyboard", [])
        if len(rows) == 2 and rows[0] and rows[1]:
            url = rows[0][0].get("url")
            if trusted_link(url):
                return url
        return None

    def approve(self, query):
        msg = query.get("message") or {}
        media = msg.get("photo")
        image = media[-1] if media else {}
        if media and not (image.get("file_id") and image.get("file_unique_id")):
            return
        mid = msg.get("message_id")
        text = msg.get("caption") if media else msg.get("text")
        url = self.source_url(msg)
        if not (url and mid and text and msg.get("from", {}).get("id") == self.identity["id"]
                and hmac.compare_digest(str(query.get("data", "")).encode(),
                                        self.signature(mid, text, image.get("file_unique_id"), url).encode())):
            return
        if not 0 <= time.time() - msg.get("date", 0) <= TTL:
            self.private("Approval expired. Request a fresh /post.")
            return
        if not self.can_post():
            self.private(f"Cannot post. Check Post Messages permission in {CHANNEL}.")
            return
        # An identical second edit is rejected. Never retry an uncertain channel send.
        if media:
            self.api("editMessageCaption", chat_id=self.owner, message_id=mid,
                     caption="Draft closed · " + CHANNEL, reply_markup={"inline_keyboard": []})
        else:
            self.api("editMessageText", chat_id=self.owner, message_id=mid,
                     text="Draft closed · " + CHANNEL + "\n\n" + text,
                     reply_markup={"inline_keyboard": []}, link_preview_options={"is_disabled": True})
        try:
            if media:
                sent = self.send_public("sendPhoto", photo=image["file_id"], caption=text, **({"caption_entities": bold_sections(text)} if bold_sections(text) else {}))
            else:
                sent = self.send_public("sendMessage", text=text, entities=bold_sections(text),
                                link_preview_options={"is_disabled": True})
        except RuntimeError:
            self.private("Delivery uncertain. Check the channel before requesting another draft.")
            return
        self.private(f'Published https://t.me/{CHANNEL[1:]}/{sent["message_id"]}')

    def attach(self, msg):
        original = msg.get("reply_to_message") or {}
        mid = original.get("message_id")
        text = original.get("text")
        buttons = (original.get("reply_markup") or {}).get("inline_keyboard", [])
        url = self.source_url(original)
        if not (url and mid and text and fits_caption(text) and buttons and buttons[0]
                and original.get("from", {}).get("id") == self.identity["id"]
                and 0 <= time.time() - original.get("date", 0) <= TTL
                and buttons[1][0].get("callback_data") == self.signature(mid, text, None, url)):
            return self.private("សូមឆ្លើយតបទៅសេចក្ដីព្រាងជាអត្ថបទដែលនៅមានសុពលភាព។ /post")
        self.api("editMessageText", chat_id=self.owner, message_id=mid,
                 text="Draft closed · " + CHANNEL + "\n\n" + text,
                 reply_markup={"inline_keyboard": []}, link_preview_options={"is_disabled": True})
        self.review(text, msg["photo"][-1]["file_id"], url)

    def handle(self, update):
        query = update.get("callback_query")
        msg = (query or update).get("message") or {}
        chat = msg.get("chat", {})
        if (chat.get("type") != "private" or chat.get("id") != self.owner
                or (query or msg).get("from", {}).get("id") != self.owner):
            return
        if query:
            action = query.get("data", "")
            if action.startswith("revise:"):
                return self.revise(msg, action, "Recheck every fact and correct any Khmer translation errors.")
            return self.approve(query)
        age = time.time() - msg.get("date", 0)
        if not 0 <= age <= COMMAND_TTL:
            if msg.get("text", "").split("@")[0].split(" ")[0].lower() == "/post":
                self.private("សំណើនេះផុតកំណត់ហើយ។ សូមផ្ញើ /post ម្ដងទៀត។")
            return
        original = msg.get("reply_to_message") or {}
        if msg.get("text", "").startswith("/edit ") and self.source_url(original):
            action = original["reply_markup"]["inline_keyboard"][1][0].get("callback_data", "")
            if action.startswith("revise:"):
                return self.revise(original, action, msg["text"][6:].strip())
        if msg.get("photo") and msg.get("reply_to_message"):
            return self.attach(msg)
        words = msg.get("text", "").lower().split()
        command = words[0].split("@")[0] if words else ""
        if command == "/status":
            return self.private(f"Online. {CHANNEL} " + ("Channel ready." if self.can_post() else
                                               "Channel posting permission missing or unavailable."))
        if command == "/remember":
            note = msg.get("text", "").split(None, 1)
            if len(note) < 2 or not note[1].strip():
                return self.private("Usage: /remember <lesson to apply in future prompts>")
            try:
                entry = add_lesson(note[1])
            except ValueError as exc:
                return self.private(str(exc))
            return self.private(f"Saved lesson {entry['id']}: {entry['text']}")
        if command == "/lessons":
            items = load_lessons()
            if not items:
                return self.private("No saved lessons yet. Use /remember <lesson> to add one.")
            return self.private("\n".join(f"{e['id']} [{e['scope']}]: {e['text']}" for e in items))
        if command == "/forget":
            if len(words) < 2:
                return self.private("Usage: /forget <id> (e.g. /forget L1)")
            if remove_lesson(words[1]):
                return self.private(f"Removed lesson {words[1].upper()}.")
            return self.private(f"Lesson not found: {words[1].upper()}")
        if command not in ("/news", "/tech", "/cambodia", "/post"):
            return self.private(HELP)
        draft = command == "/post"
        topic = words[1] if draft and len(words) > 1 else ("news" if draft else command[1:])
        if draft:
            logging.info("Owner draft request received after %d seconds", int(age))
            self.private("កំពុងពិនិត្យប្រភពព័ត៌មាន និងរៀបចំសេចក្ដីព្រាងជាភាសាខ្មែរ។")
        try:
            result = report(topic, draft)
        except Exception:
            self.private("មិនអាចផ្ទៀងផ្ទាត់ព័ត៌មានបាននៅពេលនេះទេ។ សូមព្យាយាមម្ដងទៀត។")
            raise
        if not result and draft:
            return self.private("មិនទាន់មានព័ត៌មានដែលមានប្រភពដើម និងព័ត៌មានលម្អិតគ្រប់គ្រាន់សម្រាប់រៀបចំសេចក្ដីព្រាងក្នុងរយៈពេល ២៤ ម៉ោងចុងក្រោយនេះទេ។")
        if not result:
            logging.info("No reviewed story available for private request")
            return self.private("មិនមានព័ត៌មានបច្ចេកវិទ្យាដែលឆ្លងកាត់ការត្រួតពិនិត្យក្នុងរយៈពេល ២៤ ម៉ោងចុងក្រោយនេះទេ។")
        if draft:
            return self.review(result["text"], result.get("photo"), result["url"])
        for story in result:
            if not private_photo(self.api, self.owner, story.get("photo"), story["text"]):
                self.private(story["text"])

    def poll(self, listen_seconds=0):
        if self.api("getWebhookInfo").get("url"):
            raise RuntimeError("Existing webhook detected. Use a dedicated polling bot.")
        # Keep polling briefly for the owner's response after delivering a draft.
        # Bound each wait so the Telegram timeout stays below our HTTP timeout.
        deadline = time.monotonic() + listen_seconds
        offset = None
        failed = False
        while True:
            wait = max(0, min(15, int(deadline - time.monotonic())))
            args = dict(timeout=wait, limit=50, allowed_updates=["message", "callback_query"])
            if offset is not None:
                args["offset"] = offset
            # Retry only the read. Never replay an uncertain Telegram send.
            for attempt in range(3):
                try:
                    updates = self.api("getUpdates", **args)
                    break
                except RuntimeError as exc:
                    if attempt == 2 or str(exc) != "getUpdates unavailable":
                        raise
                    logging.warning("Temporary Telegram polling failure, retrying")
                    time.sleep(2 ** attempt)
            if not updates:
                if time.monotonic() + 1 < deadline:
                    continue
                logging.info("Polling complete, no pending updates")
                break
            initial = self.drafts
            for update in updates:
                # Acknowledge only this update and earlier ones. Later commands
                # remain queued if the runner stops during model generation.
                offset = update["update_id"] + 1
                self.api("getUpdates", offset=offset, limit=1, timeout=0)
                try:
                    self.handle(update)
                except Exception as exc:
                    logging.error("Update failed (%s), no automatic replay", type(exc).__name__)
                    failed = True
            if listen_seconds and self.drafts > initial:
                deadline = max(deadline, time.monotonic() + 100)
            if time.monotonic() + 1 >= deadline:
                break
        if failed:
            raise RuntimeError("One or more commands failed. Check delivery before retrying.")


def main():
    logging.basicConfig(level=logging.INFO)
    token = os.getenv("RADAR_BOT_TOKEN", "").strip()
    if token and token == os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        raise SystemExit("Use a separate RADAR_BOT_TOKEN")
    bot = Bot(token, os.getenv("TELEGRAM_CHAT_ID", "").strip())
    if os.getenv("RADAR_SETUP") == "true":
        bot.api("setMyCommands", commands=[dict(command=k, description=v) for k, v in COMMANDS.items()],
                scope={"type": "chat", "chat_id": bot.owner})
        logging.info("Private menu installed. %s permission verified: %s", CHANNEL, bot.can_post())
    bot.poll(listen_seconds=150)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

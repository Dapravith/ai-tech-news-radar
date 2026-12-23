"""Private Telegram commands and explicit, single-use channel approvals."""
import hashlib
import hmac
import json
import logging
import os
import re
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from datetime import timedelta

from private_trends import collect, edit, shortlist
from trending_radar import utc_now

CHANNEL = "@agenttexh"
TTL = 1800
COMMAND_TTL = 6 * 3600
COMMANDS = {
    "news": "Top technology news",
    "tech": "Technology",
    "cambodia": "Cambodian technology",
    "post": "Review one draft privately before posting",
    "status": "Check channel permissions",
    "help": "Show available commands",
}
HELP = "\n".join(f"/{k} — {v}" for k, v in COMMANDS.items())
HELP += "\n/post tech or /post cambodia • Approval expires in 30 minutes."


def telegram(token, method, **args):
    request = Request(f"https://api.telegram.org/bot{token}/{method}",
                      data=json.dumps(args).encode(), headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=25) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f"{method} HTTP {exc.code}") from None
    except Exception:
        raise RuntimeError(f"{method} unavailable") from None
    if not result.get("ok"):
        raise RuntimeError(f"{method} rejected")
    return result["result"]


def report(topic, draft):
    articles, _ = collect()
    rows = shortlist(articles, {}, utc_now(), timedelta(days=1), topic)
    stories = edit(rows)
    if not stories:
        return None
    return "\n\n".join(r["text"] for r in stories[:1 if draft else 2])


class Bot:
    def __init__(self, token, owner):
        if not token or not re.fullmatch("[1-9][0-9]*", owner):
            raise ValueError("Set RADAR_BOT_TOKEN and positive TELEGRAM_CHAT_ID")
        self.owner = int(owner)
        self.token = token
        self.drafts = 0
        self.identity = self.api("getMe")

    def api(self, method, **args):
        return telegram(self.token, method, **args)

    def can_post(self):
        try:
            member = self.api("getChatMember", chat_id=CHANNEL, user_id=self.identity["id"])
            return member.get("status") == "administrator" and member.get("can_post_messages") is True
        except RuntimeError:
            return False

    def private(self, text, **args):
        return self.api("sendMessage", chat_id=self.owner, text=text,
                        link_preview_options={"is_disabled": True}, **args)

    def signature(self, mid, text):
        payload = json.dumps(["khmer-tech-v1", CHANNEL, self.owner, mid, text], ensure_ascii=False).encode()
        return "publish:" + hmac.new(self.token.encode(), payload, hashlib.sha256).hexdigest()[:32]

    def review(self, text):
        # Bind approval to Telegram's returned text and message ID, never regenerated content.
        sent = self.private(text)
        mid = sent["message_id"]
        button = dict(text=f"អនុម័ត → {CHANNEL} (៣០ នាទី)",
                      callback_data=self.signature(mid, sent["text"]))
        try:
            self.api("editMessageReplyMarkup", chat_id=self.owner, message_id=mid,
                     reply_markup={"inline_keyboard": [[button]]})
        except RuntimeError:
            self.private("មិនអាចភ្ជាប់ប៊ូតុងអនុម័តបានទេ។ សូមផ្ញើ /post ម្ដងទៀត។")
            raise
        self.drafts += 1
        logging.info("Private draft delivered with approval button")

    def approve(self, query):
        msg = query.get("message") or {}
        mid, text = msg.get("message_id"), msg.get("text")
        if not (mid and text and msg.get("from", {}).get("id") == self.identity["id"]
                and hmac.compare_digest(str(query.get("data", "")).encode(),
                                        self.signature(mid, text).encode())):
            return
        if not 0 <= time.time() - msg.get("date", 0) <= TTL:
            self.private("Approval expired. Request a fresh /post.")
            return
        if not self.can_post():
            self.private(f"Cannot post. Check Post Messages permission in {CHANNEL}.")
            return
        # An identical second edit is rejected. Never retry an uncertain channel send.
        self.api("editMessageText", chat_id=self.owner, message_id=mid,
                 text="Approval received · " + CHANNEL + "\n\n" + text,
                 reply_markup={"inline_keyboard": []}, link_preview_options={"is_disabled": True})
        try:
            sent = self.api("sendMessage", chat_id=CHANNEL, text=text,
                            link_preview_options={"is_disabled": True})
        except RuntimeError:
            self.private("Delivery uncertain. Check the channel before requesting another draft.")
            return
        self.private(f'Published https://t.me/{CHANNEL[1:]}/{sent["message_id"]}')

    def handle(self, update):
        query = update.get("callback_query")
        msg = (query or update).get("message") or {}
        chat = msg.get("chat", {})
        if (chat.get("type") != "private" or chat.get("id") != self.owner
                or (query or msg).get("from", {}).get("id") != self.owner):
            return
        if query:
            return self.approve(query)
        age = time.time() - msg.get("date", 0)
        if not 0 <= age <= COMMAND_TTL:
            if msg.get("text", "").split("@")[0].split(" ")[0].lower() == "/post":
                self.private("សំណើនេះផុតកំណត់ហើយ។ សូមផ្ញើ /post ម្ដងទៀត។")
            return
        words = msg.get("text", "").lower().split()
        command = words[0].split("@")[0] if words else ""
        if command == "/status":
            return self.private(f"Online. {CHANNEL} " + ("Channel ready." if self.can_post() else
                                               "Channel posting permission missing or unavailable."))
        if command not in ("/news", "/tech", "/cambodia", "/post"):
            return self.private(HELP)
        draft = command == "/post"
        topic = words[1] if draft and len(words) > 1 else ("news" if draft else command[1:])
        if draft:
            logging.info("Owner draft request received after %d seconds", int(age))
            self.private("កំពុងពិនិត្យប្រភពព័ត៌មាន និងរៀបចំសេចក្ដីព្រាងជាភាសាខ្មែរ។")
        try:
            text = report(topic, draft)
        except Exception:
            self.private("មិនអាចផ្ទៀងផ្ទាត់ព័ត៌មានបាននៅពេលនេះទេ។ សូមព្យាយាមម្ដងទៀត។")
            raise
        if not text:
            logging.info("No reviewed story available for private request")
            return self.private("មិនមានព័ត៌មានបច្ចេកវិទ្យាដែលឆ្លងកាត់ការត្រួតពិនិត្យក្នុងរយៈពេល ២៤ ម៉ោងចុងក្រោយនេះទេ។")
        return self.review(text) if draft else self.private(text)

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
            updates = self.api("getUpdates", **args)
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


if __name__ == "__main__":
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

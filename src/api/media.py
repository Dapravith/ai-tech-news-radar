"""Select editorial images from individual feed entries and deliver via Telegram."""
import json
import logging
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from src.tools.rss import tagname


IMAGE_HOSTS = {
    "It's FOSS": {"itsfoss.com", "www.itsfoss.com"},
    'BBC Technology': {'ichef.bbci.co.uk'},
    'The Guardian Technology': {'i.guim.co.uk'},
    'TechCrunch': {'techcrunch.com'},
    'Ars Technica': {'cdn.arstechnica.net', 'arstechnica.com'},
    'The Verge': {'platform.theverge.com', 'cdn.vox-cdn.com'},
    'Khmer Times': {'www.khmertimeskh.com', 'khmertimeskh.com'},
    'WIRED': {'media.wired.com'},
    'GitHub Blog': {'github.blog', 'user-images.githubusercontent.com'},
}


def publisher_image(url, source):
    try:
        parsed = urlsplit(url)
        return (parsed.scheme == 'https' and parsed.netloc in IMAGE_HOSTS.get(source, ())
                and parsed.path.lower().endswith(('.jpg', '.jpeg', '.png'))
                and not re.search(r'logo|avatar|placeholder|default[-_]image|favicon', parsed.path, re.I))
    except ValueError:
        return False


def bold_sections(text):
    """Telegram entity offsets are measured in UTF-16 code units."""
    result = []
    offset = 0
    for line in text.split('\n'):
        units = len(line.encode('utf-16-le')) // 2
        if units and line.startswith(('⚡', '📌', '💡', '📱', '🤖', '💬', '🟠', '🔴', '🟢', '🟡', '🌅')):
            result.append(dict(type='bold', offset=offset, length=units))
        elif line.startswith('• ') and '៖' in line:
            label = line.split('៖', 1)[0][2:]
            if label and len(label) <= 55:
                result.append(dict(type='bold', offset=offset+2, length=len(label.encode('utf-16-le'))//2))
        offset += units + 1
    return result


def entry_photo(node, source):
    """Pick the largest eligible image in this item. Never use feed-level artwork."""
    images = []
    for child in node.iter():
        if tagname(child) not in ('thumbnail', 'content', 'enclosure'):
            continue
        url = child.get('url', '')
        try:
            width = int(child.get('width', '0'))
        except ValueError:
            continue
        if not publisher_image(url, source) or (width and width < 200):
            continue
        images.append((width, url))
    return max(images, default=(0, None))[1]


class PhotoRejected(RuntimeError):
    """Definite bad request. Do not retry an ambiguous network failure."""


def fits_caption(text):
    return len(text.encode('utf-16-le')) <= 2048


def telegram(token, method, **args):
    try:
        request = Request(f"https://api.telegram.org/bot{token}/{method}",
                          data=json.dumps(args).encode(), headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=25) as response:
            result = json.load(response)
    except HTTPError as exc:
        if exc.code >= 500 or exc.code == 408:
            raise RuntimeError(f"{method} unavailable") from None
        if method == "sendPhoto" and exc.code == 400:
            raise PhotoRejected("Photo rejected") from None
        raise RuntimeError(f"{method} HTTP {exc.code}") from None
    except Exception:
        raise RuntimeError(f"{method} unavailable") from None
    if isinstance(result, dict) and result.get("ok") is False:
        raise RuntimeError(f"{method} rejected")
    if not isinstance(result, dict) or result.get("ok") is not True or result.get("result") is None:
        raise RuntimeError(f"{method} unavailable")
    return result["result"]


def private_photo(api, owner, photo, text):
    if photo and fits_caption(text):
        try:
            return api('sendPhoto', chat_id=owner, photo=photo, caption=text,
                       caption_entities=bold_sections(text))
        except PhotoRejected:
            logging.warning('Telegram declined the image. Using a private text preview.')
    return None


def send_telegram(message, token, chat_id):
    telegram(token, "sendMessage", chat_id=chat_id, text=message, parse_mode="HTML",
             disable_web_page_preview=True)

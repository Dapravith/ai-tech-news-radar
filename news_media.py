"""Select editorial images from individual feed entries and deliver via Telegram."""
import json
import logging
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from news_radar import tagname


IMAGE_HOSTS = {
    'BBC Technology': {'ichef.bbci.co.uk'},
    'The Guardian Technology': {'i.guim.co.uk'},
    'TechCrunch': {'techcrunch.com'},
    'Ars Technica': {'cdn.arstechnica.net', 'arstechnica.com'},
    'The Verge': {'platform.theverge.com', 'cdn.vox-cdn.com'},
    'Khmer Times': {'www.khmertimeskh.com', 'khmertimeskh.com'},
    'WIRED': {'media.wired.com'},
    'GitHub Blog': {'github.blog', 'user-images.githubusercontent.com'},
}


def entry_photo(node, source):
    """Pick the largest eligible image in this item. Never use feed-level artwork."""
    images = []
    for child in node.iter():
        if tagname(child) not in ('thumbnail', 'content', 'enclosure'):
            continue
        url = child.get('url', '')
        try:
            parsed = urlsplit(url)
            width = int(child.get('width', '0'))
        except ValueError:
            continue
        if (parsed.scheme != 'https' or parsed.netloc not in IMAGE_HOSTS.get(source, ())
                or not parsed.path.lower().endswith(('.jpg', '.jpeg', '.png'))
                or re.search(r'logo|avatar|placeholder|default[-_]image|favicon', parsed.path, re.I)
                or (width and width < 200)):
            continue
        images.append((width, url))
    return max(images, default=(0, None))[1]


class PhotoRejected(RuntimeError):
    """Definite bad request. Do not retry an ambiguous network failure."""


def fits_caption(text):
    return len(text.encode('utf-16-le')) <= 2048


def telegram(token, method, **args):
    request = Request(f"https://api.telegram.org/bot{token}/{method}",
                      data=json.dumps(args).encode(), headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=25) as response:
            result = json.load(response)
    except HTTPError as exc:
        if method == "sendPhoto" and exc.code == 400:
            raise PhotoRejected("Photo rejected") from None
        raise RuntimeError(f"{method} HTTP {exc.code}") from None
    except Exception:
        raise RuntimeError(f"{method} unavailable") from None
    if not result.get("ok"):
        raise RuntimeError(f"{method} rejected")
    return result["result"]



def private_photo(api, owner, photo, text):
    if photo and fits_caption(text):
        try:
            return api('sendPhoto', chat_id=owner, photo=photo, caption=text)
        except PhotoRejected:
            logging.warning('Telegram declined the image. Using a private text preview.')
    return None

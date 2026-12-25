"""Parse public RSS and Atom feeds into normalized article records."""
from __future__ import annotations

import html
from html.parser import HTMLParser
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
    def handle_data(self, data):
        self.parts.append(data)


def clean(value: str, limit: int = 300) -> str:
    extractor = TextExtractor()
    extractor.feed(value or '')
    txt = html.unescape(' '.join(extractor.parts))
    txt = re.sub(r'\s+', ' ', txt).strip()
    return txt[:limit]


def tagname(node):
    return node.tag.split('}', 1)[-1].lower()


def child_text(node, names):
    for child in node:
        if tagname(child) in names and (child.text or '').strip():
            return child.text.strip()
    return ''


def get_link(node):
    for ch in node:
        if tagname(ch) == 'link':
            if ch.attrib.get('href') and ch.attrib.get('rel', 'alternate') == 'alternate':
                return ch.attrib['href']
            if (ch.text or '').strip():
                return ch.text.strip()
    # Some RSS feeds (notably Hugging Face) use permalink GUID instead of <link>.
    for ch in node:
        if tagname(ch) == 'guid' and ch.attrib.get('isPermaLink', '').lower() == 'true':
            return (ch.text or '').strip()
    return ''


def parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def normalize_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ('https', 'http') or not parsed.netloc:
        return ''
    filtered = [(k, v) for k, v in parse_qsl(parsed.query) if not k.lower().startswith('utm_')
                and k.lower() not in ('ref', 'fbclid', 'gclid')]
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip('/') or '/', '', urlencode(filtered), ''))


def feed_entries(raw, source, *, original_date=False):
    dates = {'pubdate', 'published'} if original_date else {'pubdate', 'published', 'updated', 'date'}
    for node in ET.fromstring(raw).iter():
        if tagname(node) not in ('item', 'entry'):
            continue
        title = clean(child_text(node, {'title'}), 180)
        url = normalize_url(get_link(node))
        pub = parse_datetime(child_text(node, dates))
        summary = clean(child_text(node, {'description', 'summary', 'content'}), 300)
        # Google News is an index, not an original publisher. RSS <source>
        # identifies the outlet that reported a headline; never attribute
        # its claims to Google News itself.
        publisher = clean(child_text(node, {'source'}), 100) if source.startswith('Google News') else ''
        if title and url and pub:
            item = {'title': title, 'url': url, 'published': pub, 'source': source, 'summary': summary}
            if publisher:
                item['publisher'] = publisher
            yield node, item


def parse_feed(raw: bytes, source: str) -> list[dict]:
    return [item for _, item in feed_entries(raw, source)]


def fetch_feed(source: str, url: str) -> list[dict]:
    req = Request(url, headers={'User-Agent': 'AI-Tech-Radar/1.0 (personal RSS reader)',
                                'Accept': 'application/rss+xml, application/atom+xml, application/xml, text/xml'})
    with urlopen(req, timeout=18) as response:
        content = response.read(2_000_000)
    return parse_feed(content, source)

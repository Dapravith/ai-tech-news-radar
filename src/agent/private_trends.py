"""Khmer technology editor shared by private alerts and owner-approved drafts."""
import argparse
import hashlib
import json
import logging
import os
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from html import escape
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPRedirectHandler
from pathlib import Path
from urllib.parse import quote_plus, urlsplit
from urllib.request import Request, urlopen

from src.tools.clock import TZ_KH
from src.tools.rss import clean, feed_entries, parse_datetime, tagname
from src.models import direct
from src.models.openrouter import complete, selected_model
from src.prompts.khmer import COPY_RULES, EVIDENCE_RULES, REVIEW, VERIFY, WRITE
from src.harness.trace import record_gate, count as record_count
from src.api.media import entry_photo, private_photo, publisher_image, send_telegram, telegram
from src.agent.lessons import format_lessons
from src.agent.trending_radar import FEEDS, load_state, select_stories, utc_now

WINDOW = timedelta(hours=3)
COOLDOWN = timedelta(minutes=5)
CATCH_UP = timedelta(hours=12)
LOCAL = 'Cambodia'
GLOBAL = 'Technology'
QUERY = 'Cambodia (technology OR digital OR cybersecurity OR fintech OR telecom OR AI) when:1d'
SOURCES = FEEDS[GLOBAL] + FEEDS[LOCAL] + [
    ('Google News Cambodia Tech', 'https://news.google.com/rss/search?q=' +
     quote_plus(QUERY) + '&hl=en-US&gl=US&ceid=US:en'),
    ('The Guardian Technology', 'https://www.theguardian.com/technology/rss'),
    ('TechCrunch', 'https://techcrunch.com/feed/'),
    ("It's FOSS", 'https://feed.itsfoss.com/'),
    ('Ars Technica', 'https://feeds.arstechnica.com/arstechnica/index'),
    ('The Verge', 'https://www.theverge.com/rss/index.xml'),
    ('WIRED', 'https://www.wired.com/feed/rss'),
    ('Khmer Times', 'https://www.khmertimeskh.com/feed/'),
]
HOSTS = {"It's FOSS": ('itsfoss.com',), 'BBC Technology': ('bbc.com', 'bbc.co.uk'), 'GitHub Blog': ('github.blog', 'blog.github.com'),
         'TechCrunch': ('techcrunch.com',), 'Ars Technica': ('arstechnica.com',),
         'The Verge': ('theverge.com',), 'WIRED': ('wired.com',),
         'Khmer Times': ('khmertimeskh.com',),
         'The Guardian Technology': ('theguardian.com',)}
KH = re.compile(r'\b(?:cambodia\w*|khmer|phnom penh|bakong|khqr)\b|កម្ពុជា|ខ្មែរ|ភ្នំពេញ', re.I)
TECH = re.compile(
    r'\b(?:ai|artificial intelligence|machine learning|llms?|openai|anthropic|chatgpt|'
    r'vulnerabilit(?:y|ies)|zero-day|security (?:patch|flaw|update|alert)|phishing|'
    r'xbox|roblox|playstation|data analytics|software|hardware|apps?|tech(?:nology|nologies)?|digital|cyber\w*|malware|ransomware|'
    r'data (?:cent(?:er|re)s?|breach\w*|privacy)|hackers?|chipsets?|chips?|semiconductors?|'
    r'robots?|robotics|telecom\w*|internet|5g|smartphones?|iphone\w*|android|fintech|'
    r'cloud computing|blockchain|open source|github|bakong|khqr|satellites?|quantum computing)\b'
    r'|បច្ចេកវិទ្យា|ឌីជីថល|បញ្ញាសិប្បនិម្មិត|អ៊ីនធឺណិត|សន្តិសុខសាយប័រ', re.I)
MONTHS = 'មករា កុម្ភៈ មីនា មេសា ឧសភា មិថុនា កក្កដា សីហា កញ្ញា តុលា វិច្ឆិកា ធ្នូ'.split()
DIGITS = str.maketrans('0123456789', '០១២៣៤៥៦៧៨៩')
BLOCK = re.compile(r'[#@<>/\\]|www\.|https?[:：]|\w[.。][a-z]{2,}\b|[\u202a-\u202e\u2066-\u2069]', re.I)


def trusted_link(url, source=None):
    """Only accept direct HTTPS article URLs on an approved publisher host."""
    if not isinstance(url, str) or len(url) > 1500 or re.search(r'[\s\\\x00-\x1f]', url):
        return False
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    hosts = HOSTS.get(source, ()) if source is not None else sum(HOSTS.values(), ())
    return (u.scheme == 'https' and bool(u.path.strip('/'))
            and any(u.netloc in (h, 'www.' + h) for h in hosts))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class ArticleText(HTMLParser):
    """Collect visible paragraphs inside the article, excluding sidebars."""
    def __init__(self):
        super().__init__()
        self.depth = self.skip = self.entry = 0
        self.buffer = None
        self.paragraphs = []
        self.poster = None

    def handle_starttag(self, tag, attrs):
        if tag == 'meta' and dict(attrs).get('property') == 'og:image':
            self.poster = dict(attrs).get('content')
        if tag in ('script', 'style', 'aside', 'nav', 'footer', 'noscript'):
            self.skip += 1
        if tag == 'article':
            self.depth += 1
        if tag == 'div' and (self.entry or 'wp-block-post-content' in (dict(attrs).get('class') or '').split()):
            self.entry += 1
        if tag == 'p' and (self.depth == 1 or self.entry) and not self.skip:
            self.buffer = []

    def handle_data(self, data):
        if self.buffer is not None and not self.skip:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'aside', 'nav', 'footer', 'noscript'):
            self.skip = max(0, self.skip-1)
        if tag == 'article':
            self.depth = max(0, self.depth-1)
        if tag == 'div' and self.entry:
            self.entry -= 1
        if tag == 'p' and self.buffer is not None:
            text = ' '.join(''.join(self.buffer).split())
            if len(text) >= 50 and not re.search(r'subscribe|newsletter|cookie policy|sign up', text, re.I):
                self.paragraphs.append(text)
            self.buffer = None


def enrich(row):
    if not row.get('from_feed') or not trusted_link(row['url'], row['source']) or (len(row['summary']) >= 900 and row.get('photo')):
        return row
    try:
        url = row['url']
        if (row['source'] in ('TechCrunch', "It's FOSS") and not url.endswith('/')
                and '?' not in url and '#' not in url):
            url += '/'
        request = Request(url, headers={'User-Agent': 'AI-Tech-Radar/1.0'})
        with build_opener(NoRedirect).open(request, timeout=6) as response:
            if response.headers.get_content_type() != 'text/html':
                return row
            parser = ArticleText()
            parser.feed(response.read(900000).decode('utf-8', 'ignore'))
        pieces = dict.fromkeys([row['summary'], *parser.paragraphs[:6]])
        poster = parser.poster if parser.poster and publisher_image(parser.poster, row['source']) else None
        return dict(row, summary=' '.join(pieces).strip()[:3600], photo=poster or row.get('photo'))
    except Exception:
        return row


def dated_feed(raw, source):
    rows = []
    for node, row in feed_entries(raw, source, original_date=True):
        link = row['url']
        # Convert only the publisher's known tracking path. Never follow arbitrary redirects.
        if source == "It's FOSS":
            match = re.fullmatch(r'https://feed\.itsfoss\.com/link/\d+/\d+/([a-z0-9-]+)', link)
            if match:
                row['url'] = 'https://itsfoss.com/' + match[1]
            if not trusted_link(row['url'], source):
                continue
        excerpts = (clean(child.text, 3600) for child in node
                    if child.text and tagname(child) in ('description', 'summary', 'encoded', 'content'))
        rows.append(dict(row, photo=entry_photo(node, source), from_feed=True,
                         summary=max(excerpts, key=len, default='') or row['summary']))
    return rows


def collect():
    def read(feed):
        name, url = feed
        try:
            with urlopen(Request(url, headers={'User-Agent': 'AI-Tech-Radar/1.0'}), timeout=16) as resp:
                return dated_feed(resp.read(2_000_000), name)
        except Exception as exc:
            logging.warning('%s unavailable (%s)', name, type(exc).__name__)
            return []

    with ThreadPoolExecutor(max_workers=11) as pool:
        batches = list(pool.map(read, SOURCES))
    count = sum(bool(batch) for batch in batches)
    record_count('feeds_ready', count)
    record_count('feeds_total', len(SOURCES))
    logging.info('%d/%d feeds returned entries', count, len(SOURCES))
    if not count:
        raise RuntimeError('No usable RSS entries')
    return [row for batch in batches for row in batch], count < len(SOURCES)


def headline(row):
    normalized = ' '.join(row['title'].casefold().split())
    return 'title:' + hashlib.sha256(normalized.encode()).hexdigest()


def shortlist(articles, seen, now, window, topic='news', *, direct=False):
    pool = []
    for row in articles:
        title, source = row['title'], row['source']
        if direct and not trusted_link(row['url'], source):
            continue
        indexed = source.startswith('Google News')
        hosts = ('news.google.com',) if indexed else HOSTS.get(source, ())
        url = urlsplit(row['url'])
        if url.scheme != 'https' or not any(url.hostname in (h, 'www.' + h) for h in hosts):
            continue
        if not now-window <= row['published'] <= now or headline(row) in seen:
            continue
        # Exclude publisher suffixes and aggregator-generated nested headlines.
        subject = title.removesuffix(' - ' + row.get('publisher', ''))
        if len(subject.strip()) < 12 or not TECH.search(subject):
            continue
        local = KH.search(subject)
        if local and not TECH.search(re.sub(r'\b(?:tech|technology|technologies)\b|បច្ចេកវិទ្យា', '', subject, flags=re.I)):
            continue
        if not local and source.startswith('Google News Cambodia'):
            continue
        category = LOCAL if local else GLOBAL
        if topic == 'cambodia' and category != LOCAL:
            continue
        pool.append(dict(row, category=category, summary='' if indexed else row.get('summary','')))
    # select_stories applies the repository's Google News publisher allowlist.
    # Reserve space for each region so a busy feed cannot crowd out the other.
    candidates = []
    for region in (LOCAL, GLOBAL):
        group = [r for r in pool if r['category'] == region]
        candidates.extend(select_stories(group, seen, now)[:3])
    # A local and a global headline can refer to the same normalized article.
    unique = {}
    for story in sorted(candidates, key=lambda row: row['rank'], reverse=True):
        unique.setdefault(story['id'], story)
    return list(unique.values())


# Exact editorial corrections apply only to the matching publisher and headline.
# Keep the same source/date, selection and approval path as other stories.
REVIEWED_TITLES = {
    ('BBC Technology', 'Major Xbox outage resolved after gamers were unable to log in and play games'):
        'សេវា Xbox ដំណើរការឡើងវិញ ក្រោយមានបញ្ហាដែលធ្វើឱ្យអ្នកលេងមិនអាចចូលគណនី និងលេងហ្គេមបាន',
    ('The Guardian Technology', 'Federal government joins states for first time in lawsuit against Roblox'):
        'ជាលើកដំបូង រដ្ឋាភិបាលសហព័ន្ធអាមេរិកចូលរួមជាមួយរដ្ឋនានាក្នុងការប្តឹងក្រុមហ៊ុន Roblox',
    ('Phnom Penh Post', 'Beyond campaigns: Cambodia pushes for media literacy education amid AI scam risks'):
        'កម្ពុជាជំរុញការអប់រំផ្នែកអក្ខរកម្មប្រព័ន្ធផ្សព្វផ្សាយ ដើម្បីទប់ស្កាត់ការឆបោកដោយប្រើ AI',
}

TERMS = {
    r'\b(?:scam|scams|scammers)\b': 'ឆបោក',
    r'\b(?:lawsuits?|sues?|sued)\b': 'បណ្តឹង',
    r'\bmedia literacy\b': 'អក្ខរកម្មប្រព័ន្ធផ្សព្វផ្សាយ',
}


def passages(summary):
    blocks = re.split(r'(?<!\b[A-Za-z]\.[A-Za-z]\.)(?<=[.!?។])\s+', summary)
    return {f'P{i}': block for i, block in enumerate(blocks, 1) if len(block.strip()) >= 15}


def resolve_quotes(item, sources):
    """Resolve exact per-story passage labels locally, never across articles."""
    def resolve(value):
        return sources.get(value, value) if isinstance(value, str) else ''

    result = dict(item)
    for field in ('lead_quote', 'impact_quote', 'answer_quote', 'kind_quote'):
        result[field] = resolve(item.get(field))
    if isinstance(item.get('points'), list):
        result['points'] = [dict(p, quote=resolve(p.get('quote')))
                            for p in item['points'] if isinstance(p, dict)]
    return result


TASKS = {
    WRITE: "Write the top eligible technology news in Khmer from these records. ",
    REVIEW: "Proofread and verify these drafts in Khmer. ",
    VERIFY: "Fact-check these approved Khmer drafts against their evidence. ",
}


def role_model(prompt):
    """The reviewer inherits the primary provider. Verification is opt-in."""
    role = {WRITE: '', REVIEW: 'REVIEW', VERIFY: 'VERIFY'}[prompt]
    if prompt == VERIFY and not (os.getenv('RADAR_VERIFY_PROVIDER', '').strip()
                                 or os.getenv('RADAR_VERIFY_MODEL', '').strip()):
        return None
    name = direct.provider(role)
    if name != 'openrouter':
        return direct.model_name(name)
    writer = selected_model("RADAR_MODEL", "chatgpt")
    if prompt == WRITE:
        return writer
    if prompt == REVIEW:
        return selected_model("RADAR_REVIEW_MODEL", writer)
    return selected_model("RADAR_VERIFY_MODEL", writer)


def model(prompt, data, model_id=None):
    if prompt == WRITE:
        for stage in (WRITE, REVIEW, VERIFY):
            route = role_model(stage)
            if route:
                direct.check_config(route)
    lessons = format_lessons("khmer") if prompt in (WRITE, REVIEW) else ""
    model_id = model_id or role_model(prompt)
    system = prompt + COPY_RULES + EVIDENCE_RULES + lessons
    user = TASKS[prompt] + json.dumps(data, ensure_ascii=False)
    if direct.route_provider(model_id) != 'openrouter':
        return direct.complete(model_id, system, user)
    return complete(system, user, key=os.environ["OPENROUTER_API_KEY"].strip(),
                    model=model_id, max_tokens=2400)


def numbers(text):
    return set(re.findall(r'\d+(?:[.,]\d+)*%?', text.translate(str.maketrans('០១២៣៤៥៦៧៨៩','0123456789'))))


def khmer_prose(part):
    """Screen for mixed-script or damaged output after editorial review."""
    value = unicodedata.normalize('NFKC', part)
    if '�' in value or re.search(r'្(?![ក-អ])', value):
        return False
    # Permit Latin brands and abbreviations alongside meaningful Khmer text.
    letters = [c for c in value if c.isalpha() and c != 'ៗ']
    khmer = sum('ក' <= c <= 'ឳ' for c in letters)
    return (khmer >= 3 and khmer * 3 >= len(letters)
            and all('ក' <= c <= 'ឳ' or c.isascii() for c in letters))


LABELS = {
    'GOOD': '🟢 [ដំណឹងល្អ]',
    'WARNING': '🟡 [ការព្រមាន]',
    'HIGH': '🟠 [កម្រិតហានិភ័យ៖ HIGH — ការព្រមានសុវត្ថិភាព និងវិធីការពារខ្លួន]',
    'CRITICAL': '🔴 [កម្រិតអាសន្ន៖ CRITICAL — មានការវាយប្រហារកំពុងកើតឡើង សូមធ្វើបច្ចុប្បន្នភាពជាបន្ទាន់]',
}


def story_kind(row, item, impact):
    """Require source evidence in addition to the editor's severity judgment."""
    kind, quote = item.get('kind'), item.get('kind_quote')
    if (not isinstance(kind, str) or kind not in LABELS or not isinstance(quote, str)
            or quote not in passages(row['summary']).values()):
        return 'NEWS'
    if kind in ('GOOD', 'WARNING'):
        return kind
    if not impact or re.search(r'\b(no|not|never|could|might|possible|unconfirmed|previously|hypothetical|false|denied|unlikely|if|whether|once|formerly|rumor|unverified)\b|មិនទាន់', quote, re.I):
        return 'WARNING'
    if not re.search(r'security|vulnerabilit|exploit|attack|malware|phishing|cyber|ការវាយប្រហារ|សន្តិសុខ|ចន្លោះប្រហោង', quote, re.I):
        return 'WARNING'
    if kind == 'HIGH' and re.search(r'\bhigh[- ](?:severity|risk|impact)\b|severity[: ]+high\b|ហានិភ័យខ្ពស់', quote, re.I):
        return 'HIGH'
    action = item.get('impact_quote')
    if action not in passages(row['summary']).values():
        return 'WARNING'
    # Escalate only direct statements, never a claim nested in a denial or question.
    active = re.fullmatch(
        r'(?:(?:the|this|these) )?(?:vulnerabilit(?:y|ies)|flaws?|systems?|devices?|CVE-\d{4}-\d+) '
        r'(?:is|are) (?:being actively exploited|actively exploited|under active attack)[.!]?'
        r'|(?:ប្រព័ន្ធ|ឧបករណ៍|កម្មវិធី)(?:នេះ|ទាំងនេះ)?កំពុងរងការវាយប្រហារ។?', quote.strip(), re.I)
    urgent = re.search(r'\b(?:patch|update|upgrade)(?:\s+\w+){0,4}\s+(?:immediately|now|urgently)\b|អាប់ដេតជាបន្ទាន់', action, re.I)
    if (kind == 'CRITICAL' and active and urgent
            and not re.search(r'\b(?:no|not|never|avoid|unnecessary)\b|កុំ', action, re.I)
            and re.search(r'បច្ចុប្បន្នភាព|អាប់ដេត', impact)):
        return 'CRITICAL'
    return 'WARNING'


def story_icon(title):
    if re.search(r'android|iphone|smartphone|pixel|galaxy', title, re.I):
        return '📱'
    if re.search(r'\bAI\b|ChatGPT|OpenAI|Anthropic', title, re.I):
        return '🤖'
    return '⚡️'


def legal_story(row):
    return re.search(r'\b(?:sues?|sued|lawsuits?|allegations?|accus\w*|charges?)\b',
                     row['title']+' '+row['summary'], re.I)


def render(row, item, *, brief=False, full=False, issues=None):
    def reject(reason):
        if issues is not None:
            issues.append(reason)
        logging.info('Source check rejected draft: %s', reason)
        return None

    title, lead, points, impact = (item.get('title'), item.get('lead',''),
                                    item.get('points',[]), item.get('impact',''))
    if not isinstance(lead,str):
        return reject('Lead must be text')
    if not isinstance(points, list) or len(points) > 3 or not title:
        return reject('Use a headline and a list of at most three points')
    if not isinstance(title, str):
        return reject('Title must be text')
    source = row['publisher'] if row['source'].startswith('Google News') else row['source']
    key = (source, row['title'].removesuffix(' - ' + source))
    if key in REVIEWED_TITLES:
        title = REVIEWED_TITLES[key]
    normalized = title.replace('ណ្ដ', 'ណ្ត').replace('ប្ដ', 'ប្ត').replace('\u200b','').replace(' ','')
    for pattern, term in TERMS.items():
        if re.search(pattern, row['title'], re.I) and term not in normalized:
            if term != 'បណ្តឹង' or 'ប្តឹង' not in normalized:
                return reject('Headline failed terminology check')
    # Each claim needs a whole passage. Overlapping fragments are not separate evidence.
    evidence_passages = set(passages(row['summary']).values())
    quote = item.get('lead_quote', '')
    legal = legal_story(row)
    if not row['summary'] or legal or not isinstance(quote, str) or len(quote.strip()) < 15 or quote not in evidence_passages:
        if brief:
            return reject('Missing direct lead evidence or unsuitable for automatic review')
        lead = ''
    if lead and not numbers(lead) <= numbers(quote):
        return reject('Lead numbers unsupported by lead_quote. Remove them or cite one passage supporting the entire lead')
    facts = []
    used = {quote} if lead else set()
    for point in points:
        if legal or not isinstance(point, dict):
            continue
        fact, span = point.get('text'), point.get('quote')
        if (isinstance(fact, str) and fact.strip() and isinstance(span, str)
                and len(span.strip()) >= 15 and span in evidence_passages and span not in used
                and fact not in [title, lead, *facts] and numbers(fact) <= numbers(span)):
            facts.append(fact)
            used.add(span)
    if brief and (not lead or lead.strip(' ។!') == title.strip(' ។!') or 'ការបញ្ហា' in lead):
        return reject('The lead must add a new fact beyond the title')
    span = item.get('impact_quote')
    if not (isinstance(impact, str) and impact.strip() and not legal and isinstance(span, str)
            and len(span.strip()) >= 15 and span in evidence_passages and span not in used
            and numbers(impact) <= numbers(span) and impact not in [title, lead, *facts]):
        impact = ''
    question, answer = item.get('question'), item.get('answer')
    evidence = item.get('answer_quote')
    if not (lead and isinstance(question, str) and question.endswith('?')
            and question.count('?') == 1 and len(question) <= 150
            and isinstance(answer, str) and answer.strip() and '?' not in answer
            and answer.strip(' ។!') not in [x.strip(' ។!') for x in [title, lead, *facts, impact]]
            and isinstance(evidence, str) and len(evidence.strip()) >= 15
            and evidence in evidence_passages and evidence not in used
            and (not impact or evidence != span)
            and numbers(question + ' ' + answer) <= numbers(evidence)):
        question = answer = ''
    if full and not facts:
        return reject('Supply a distinct key point backed by its own unused passage')
    if full and not answer:
        return reject('Supply a distinct answer and a question ending in ? using one unused answer_quote')
    parts = [title, lead, *facts, impact, question, answer]
    source_text = row['title'] + ' ' + row['summary']
    copy = ' '.join(parts)
    names = item.get('names', [])
    if not isinstance(names, list):
        return reject('Use a list of names')
    for index, name in enumerate(names):
        if not isinstance(name, str) or not name.strip():
            return reject(f'names[{index}] must be nonempty text')
        if name not in source_text:
            return reject(f'names[{index}] absent from source. Use exact source spelling or remove unsupported claims')
        if name not in copy:
            return reject(f'names[{index}] absent from final copy. List only names used in retained text')
    # Also catch omitted headline subjects and mixed-case product names.
    subjects = re.findall(r'\b(?:Sam Altman|Android|Claude|Gemini|Anthropic|[A-Za-z]*[a-z][A-Z][A-Za-z0-9]*)\b', row['title'])
    if any(name not in copy for name in subjects):
        return reject('Keep headline subjects and product spelling in English')
    if 'Sam Altman' in source_text and re.search(r'សាម\s*អាល់|អាល់តម៉ែន', copy):
        return reject('Keep Sam Altman in English')
    fields = ['title', 'lead', *['point'] * len(facts), 'impact', 'question', 'answer']
    for field, part in zip(fields, parts):
        if not isinstance(part, str) or len(part) > 350 or '\n' in part or '\r' in part:
            return reject(f'Invalid length or line break in {field}')
        if part and (not khmer_prose(part) or (field != 'question' and '?' in part)):
            return reject(f'Non-Khmer text or misplaced question mark in {field}')
        if part and re.search(r'🔴|🟢|🟠|🟡|\b(?:HIGH|CRITICAL)\b|កម្រិតអាសន្ន|កម្រិតហានិភ័យ៖', part):
            return reject('Remove manual severity labels')
        if part and BLOCK.search(unicodedata.normalize('NFKC', part)):
            return reject(f'Link or markup in {field}')
    if not numbers(' '.join(parts)) <= numbers(row['title']+' '+row['summary']):
        return reject('Unsupported number in headline or body')
    local = row['category'] == LOCAL
    day = row['published'].astimezone(TZ_KH)
    date = f'{day.day} {MONTHS[day.month-1]} {day.year}'.translate(DIGITS)
    if any(term in ''.join(parts).replace('\u200b','').replace(' ', '') for term in
           ('សុវត្ថិភាពខ្ពស់បំផុត', 'មិនអាចទម្លុះ', 'សុវត្ថិភាព១០០%', 'សុវត្ថិភាព100%')):
        return reject('Remove absolute security guarantees')
    kind = story_kind(row, item, impact)
    lines = [LABELS[kind]] if kind in LABELS else []
    lines.append(story_icon(row['title']) + ' ' + title)
    if lead:
        lines.append(lead)
    if facts:
        lines.append('📌 ចំណុចសំខាន់ៗដែលគួរដឹង\n' + '\n'.join('• ' + fact for fact in facts))
    if impact:
        lines.append('💡 អត្ថន័យសម្រាប់អ្នកប្រើប្រាស់\n' + impact)
    if question:
        lines.append('💬 ' + question + '\n' + answer)
    lines.append(f'📰 ប្រភព៖ {source}\n📅 ថ្ងៃចេញផ្សាយ៖ {date}')
    tag = '#CambodiaTech' if local else '#GlobalTech'
    if re.search(r'\b(?:AI|OpenAI|ChatGPT|Anthropic|artificial intelligence)\b', row['title'], re.I):
        tag += ' #AI'
    if re.search(r'cyber|security|malware|hackers?|vulnerab|សន្តិសុខ', row['title'], re.I):
        tag += ' #CyberSecurity #InfoSec #DigitalSafety'
    elif re.search(r'android|pkvm', row['title'], re.I):
        tag += ' #Android'
    elif re.search(r'xbox|gaming|playstation', row['title'], re.I):
        tag += ' #Gaming'
    if re.search(r'open[- ]source', row['title'], re.I):
        tag += ' #OpenSource'
    if kind in LABELS:
        tag += ' ' + {'GOOD':'#GoodNews', 'WARNING':'#Warning', 'HIGH':'#HighRisk', 'CRITICAL':'#CriticalAlert'}[kind]
    if local:
        tag += ' #Cambodia'
    lines.append('#TopTechToday ' + tag)
    # Keep complete evidence-backed sentences and source details intact.
    text = '\n\n'.join(lines)
    if len(text.encode('utf-16-le')) > 3500:
        return reject('Telegram length limit')
    return text


def unique_responses(responses, labels):
    """Reject the whole reply if it names a story that was never sent; skip duplicated IDs."""
    ids = [item.get('id') if isinstance(item, dict) else None for item in responses]
    if any(not isinstance(item_id, str) or item_id not in labels for item_id in ids):
        logging.warning('Model reply contained unknown or malformed items; batch rejected')
        return
    for label in labels:
        if ids.count(label) == 1:
            yield label, responses[ids.index(label)]


def gate(stage, model_id, passed, total):
    logging.info('%s (%s): %d of %d passed', stage, model_id, len(passed), total)
    record_gate(stage, model_id, len(passed), total)
    return passed


def review_drafts(evidence, *, stories=None):
    writer = role_model(WRITE)
    proposed = model(WRITE, list(evidence.values()), writer)
    drafts = gate('write', writer, {label: draft for label, draft in unique_responses(proposed, evidence)
                                    if isinstance(draft.get('title'), str)}, len(evidence))
    if stories is not None:
        # Give the first reviewer the same diagnostics as the final source check.
        evidence = evidence.copy()
        for label, draft in drafts.items():
            issues = []
            verified = resolve_quotes(draft, evidence[label]['summary'])
            render(stories[label], verified, brief=True, full=True, issues=issues)
            if issues:
                evidence[label] = dict(evidence[label], correction_required=True, validation_errors=issues)
    return check_drafts(evidence, drafts)


def check_drafts(evidence, drafts):
    if not drafts:
        return {}
    reviewer, verifier = role_model(REVIEW), role_model(VERIFY)
    verdicts = model(REVIEW, [dict(evidence=evidence[label], draft=draft) for label, draft in drafts.items()],
                     reviewer)
    approved = gate('review', reviewer, {label: verdict for label, verdict in unique_responses(verdicts, drafts)
                                         if verdict.get('approved') is True}, len(drafts))
    if not approved or verifier is None:
        return approved
    copies = [dict(evidence=evidence[label], draft={k: v for k, v in copy.items() if k != 'approved'})
              for label, copy in approved.items()]
    confirmed = {label for label, check in unique_responses(model(VERIFY, copies, verifier), approved)
                 if check.get('approved') is True}
    return gate('verify', verifier, {label: copy for label, copy in approved.items() if label in confirmed},
                len(approved))


def edit(rows, *, brief=False, revision=None, full=False, auto_review=False):
    if brief and rows:
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = [row for row in pool.map(enrich, rows)
                    if trusted_link(row['url'], row['source']) and len(row['summary'].strip()) >= 30]
    if not rows:
        return []
    stories = {f'S{index}': row for index, row in enumerate(rows, 1)}
    evidence = {label: dict(id=label, title=row['title'], summary=passages(row['summary']),
                            category=row['category'], brief_requested=brief)
                for label, row in stories.items()}
    if auto_review:
        # Lead, key point and answer each require their own source passage.
        evidence = {label: dict(record, full_required=True) for label, record in evidence.items()
                    if len(set(record['summary'].values())) >= 3 and not legal_story(stories[label])}
        if not evidence:
            logging.info('No eligible source with three distinct passages')
            return []

    issues = {}

    def validated(approved):
        output = []
        for label, verdict in approved.items():
            verified = resolve_quotes(verdict, evidence[label]['summary'])
            issues[label] = []
            text = render(stories[label], verified, brief=brief, full=full, issues=issues[label])
            if text:
                output.append(dict(stories[label], text=text))
        return gate('local checks', 'local', output, len(approved))

    try:
        if revision and len(evidence) == 1:
            evidence['S1'].update(revision_note=revision[0][:500], previous_copy=revision[1][:1750])
        approved = review_drafts(evidence, stories=stories if auto_review else None)
        output = validated(approved)
        if auto_review and approved and not output:
            logging.info('Requesting one correction before delivery')
            corrections = {label: dict(record, correction_required=True, validation_errors=issues[label])
                           for label, record in evidence.items() if label in approved}
            drafts = {label: {k: v for k, v in item.items() if k != 'approved'}
                      for label, item in approved.items()}
            record_count('corrections', len(drafts))
            output = validated(check_drafts(corrections, drafts))
            record_count('corrected', len(output))
            logging.info('Correction passed local checks for %d of %d drafts', len(output), len(drafts))
        for story in output[1:]:
            if story['category'] != output[0]['category']:
                return [output[0], story]
        return output[:2]
    except HTTPError as exc:
        # Never log the request, headers, response body or provider error text.
        if exc.url and exc.url.startswith('https://generativelanguage.googleapis.com/'):
            logging.error('Gemini HTTP %d. No post from this batch.', exc.code)
        elif exc.code == 402:
            logging.error('OpenRouter HTTP 402. Check account credits and API key spending limit. '
                          'Review stopped without retry or fallback. No post from this batch.')
        else:
            logging.error('OpenRouter HTTP %d during Khmer review. Nothing sent.', exc.code)
        raise RuntimeError('Khmer review failed') from None
    except Exception as exc:
        logging.error('Khmer review unavailable (%s). Nothing sent.', type(exc).__name__)
        raise RuntimeError('Khmer review failed') from None


def format_morning_brief(local, picks):
    day = f'{local.day} {MONTHS[local.month-1]} {local.year}'.translate(DIGITS)
    sections = ['🌅 Top Tech Morning Brief\nព័ត៌មានបច្ចេកវិទ្យាពេលព្រឹក • ' + day]
    for row in picks:
        blocks = row['text'].removeprefix(LABELS['GOOD'] + '\n\n').split('\n\n')
        sections.append('\n'.join([blocks[0], blocks[1], blocks[-2]]))
    sections.append('#TopTechMorningBrief #TechNews' +
                    (' #CambodiaTech' if any(story['category'] == LOCAL for story in picks) else ''))
    return '\n\n'.join(sections)


def morning_brief(path, seen, articles, now, deliver):
    """One overnight roundup on the first eligible run between 07:00 and noon ICT."""
    local = now.astimezone(TZ_KH)
    key = 'morning:' + local.date().isoformat()
    if not 7 <= local.hour < 12 or key in seen:
        return
    # Keep the live three-hour window for individual full posts.
    older = [story for story in articles if story['published'] < now - WINDOW]
    rows = shortlist(older, seen, now, timedelta(hours=15), direct=True)
    if not rows:
        return
    attempt = parse_datetime(seen.get('morning-attempt', ''))
    if attempt and now - attempt < timedelta(minutes=45):
        return
    reviewed = edit(rows, brief=True, full=True, auto_review=True)
    # A digest must never truncate a security warning or omit its safety advice.
    picks = [story for story in reviewed if not story['text'].startswith(('🔴','🟠','🟡'))][:2]
    if not picks:
        seen['morning-attempt'] = now.isoformat()
        save_state(path, seen, now)
        return
    def record_brief():
        seen[key] = now.isoformat()
        for story in picks:
            seen[story['id']] = seen[headline(story)] = seen[key]
        save_state(path, seen, now)

    try:
        deliver(format_morning_brief(local, picks), picks)
    except RuntimeError as exc:
        if str(exc) in ("sendPhoto unavailable", "sendMessage unavailable"):
            record_count("uncertain")
            record_brief()
            logging.error("Morning delivery uncertain. Check channel before resending.")
        raise
    record_brief()
    logging.info('Morning brief confirmed, %d stories', len(picks))


def run(path, send=False, *, review=None, public=False, morning=None):
    now = utc_now()
    seen = load_state(path)
    if any(parse_datetime(value) is None for value in seen.values()):
        raise ValueError("Invalid private delivery history")
    if send:
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if (review is None and not token) or not re.fullmatch("[1-9][0-9]*", chat):
            raise ValueError("Set a bot token and positive private TELEGRAM_CHAT_ID")
        last = parse_datetime(seen.get("last", ""))
        if last and now - last < COOLDOWN:
            logging.info('Previous delivery within five minutes')
            return

    articles, _ = collect()
    window = WINDOW if send else timedelta(days=1)
    rows = shortlist(articles, seen, now, window, direct=bool(review) or not send)
    # Prefer current news. An older plain alert or manual request should
    # never suppress the first automatic source-linked brief of the day.
    if review and send and not public and not rows:
        previous = parse_datetime(seen.get("last-linked-brief", ""))
        today = now.astimezone(TZ_KH).date()
        if previous is None or previous.astimezone(TZ_KH).date() < today:
            rows = shortlist(articles, seen, now, timedelta(days=1), direct=True)
            logging.info("Daily private review scan (24 hours), %d candidates", len(rows))
        elif not last or now - last >= WINDOW:
            rows = shortlist(articles, seen, now, CATCH_UP, direct=True)
            logging.info("Catch-up scan (12 hours), %d candidates", len(rows))
    def roundup():
        if public and send and morning:
            morning_brief(path, seen, articles, now, morning)

    if send and review and not rows:
        logging.info("No new eligible technology items in %d feed entries", len(articles))
        return roundup()
    if send and review:
        # Do not repeatedly pay for the same unchanged, rejected shortlist.
        batch = 'linked-batch:' + hashlib.sha256(json.dumps(sorted(
            (r['id'], r['title'], r['summary']) for r in rows)).encode()).hexdigest()
        rejected = parse_datetime(seen.get(batch, ''))
        if rejected and now - rejected < timedelta(hours=1):
            logging.info("Unchanged reviewed shortlist, awaiting new items")
            return roundup()
    if not send and not os.getenv(direct.KEYS[direct.provider()], '').strip():
        print('Preview without model:', len(rows), 'eligible technology stories')
        return
    selected = edit(rows, brief=bool(review) or not send, full=public or not send,
                    auto_review=not send or bool(public and review))
    if not selected:
        if send and review:
            seen[batch] = now.isoformat()
            save_state(path, seen, now)
        logging.info('No qualifying reviewed stories')
        return roundup()
    report = '\n\n'.join(row['text'] for row in selected)
    if not send:
        print(report)
        return
    def api(method, **args):
        return telegram(token, method, **args)

    for row in selected:
        if review is not None:
            try:
                review(row["text"], row.get("photo"), row["url"])
            except RuntimeError as exc:
                if public and str(exc) in ("sendPhoto unavailable", "sendMessage unavailable"):
                    # Uncertain sends must not be blindly replayed on the next scan.
                    record_count("uncertain")
                    remember(path, seen, row)
                    logging.error("Public delivery uncertain. Check channel before resending.")
                raise
            seen["last-linked-brief"] = utc_now().isoformat()
        elif not private_photo(api, chat, row.get("photo"), row["text"]):
            send_telegram(escape(row["text"]), token, chat)
        remember(path, seen, row)
        if review:
            age = int((now - row["published"]).total_seconds() / 60)
            logging.info("%s, article age %d minutes", "Public story saved" if public else "Private draft confirmed", age)
    logging.info("Telegram accepted %d stories", len(selected))
    roundup()


def remember(path, seen, row):
    # Record confirmed deliveries or uncertain public sends to prevent blind retries.
    stamp = utc_now()
    seen["last"] = stamp.isoformat()
    seen[row["id"]] = seen[headline(row)] = seen["last"]
    save_state(path, seen, stamp)


def save_state(path, seen, stamp):
    recent = {k: v for k, v in seen.items() if parse_datetime(v) >= stamp - timedelta(days=7)}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(recent, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def main():
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--state", type=Path, default=Path("out/private_seen.json"))
    args = parser.parse_args()
    run(args.state, args.send)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

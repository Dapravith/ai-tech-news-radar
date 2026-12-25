#!/usr/bin/env python3
"""Cloud-scheduled public tech news monitor, with optional AI summarization."""
from __future__ import annotations

import html
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone

from src.agent.lessons import format_lessons
from src.agent.memory import ROOT, read_state as read_seen_state
from src.api.media import send_telegram
from src.models.openrouter import complete, selected_model
from src.prompts.digest import SUMMARY
from src.tools.cli import report_parser
from src.tools.clock import report_timestamp
from src.tools.rss import clean, fetch_feed, normalize_url, parse_datetime
from src.tools.sources import fetch_sources, load_data
from src.tools.stories import make_id, similar_headline

STATE_FILE = ROOT / 'state' / 'seen.json'
TRENDING_STATE_FILE = ROOT / 'state' / 'trending_seen.json'
OUTPUT_DIR = ROOT / 'out'
FEEDS = load_data("tech_feeds.json")
KEYWORDS = load_data("tech_keywords.json")


def score(item: dict, now: datetime) -> float:
    title = item['title'].lower()
    description = item['summary'].lower()[:220]
    points = 0
    for word, weight in KEYWORDS.items():
        pattern = r'(?<!\w)' + re.escape(word) + r'(?!\w)'
        if re.search(pattern, title):
            points += weight * 2
        elif re.search(pattern, description):
            points += weight * 0.5
    if item['source'] in ('OpenAI News', 'Google AI Blog', 'Hugging Face', 'GitHub Blog', 'Kubernetes Blog', 'Cloudflare Blog', 'Python Blog', 'Spring Blog', 'UK NCSC News'):
        # Primary vendor/maintainer and public agency announcements are the
        # authoritative source for their own changes; not independent validation.
        points += 3
    hours = max((now - item['published']).total_seconds() / 3600, 0)
    return points + max(0, 24 - hours) / 15


def balanced_sources(items: list[dict], limit: int = 5, max_per_source: int = 2) -> list[dict]:
    """Prefer multiple independently maintained feeds without inventing a story."""
    selected, counts = [], {}
    for item in items:
        source = item.get('source', '')
        if counts.get(source, 0) >= max_per_source:
            continue
        selected.append(item)
        counts[source] = counts.get(source, 0) + 1
        if len(selected) >= limit:
            return selected
    # If the news window genuinely has fewer sources, fill the remaining slots.
    existing = {item['id'] for item in selected}
    for item in items:
        if len(selected) >= limit:
            break
        if item['id'] not in existing:
            selected.append(item)
            existing.add(item['id'])
    return selected


def select_items(items: list[dict], seen: dict, now: datetime, test_mode: bool, limit: int = 5) -> list[dict]:
    age = timedelta(days=7) if test_mode else timedelta(hours=24)
    shortlist = []
    for item in items:
        if now - age > item['published'] or item['published'] > now + timedelta(hours=4):
            continue
        item = dict(item)
        item['id'] = make_id(item)
        item['score'] = score(item, now)
        if item['score'] < 5 or (not test_mode and item['id'] in seen):
            continue
        shortlist.append(item)
    shortlist.sort(key=lambda i: (i['score'], i['published'].timestamp()), reverse=True)
    unique = []
    for item in shortlist:
        if any(item['url'] == other['url'] or similar_headline(item['title'], other['title']) for other in unique):
            continue
        unique.append(item)
        if len(unique) >= 22:
            break
    return balanced_sources(unique, limit) if not os.getenv('OPENROUTER_API_KEY') else unique


def shorten_sentence(value: str, size: int = 165) -> str:
    text = clean(value, size + 120)
    text = re.split(r'(?<=[.!?])\s+', text)[0]
    if len(text) > size:
        text = text[:size].rsplit(' ', 1)[0] + '…'
    return text.strip()


def ai_summarize(items: list[dict]) -> list[dict]:
    key = os.getenv('OPENROUTER_API_KEY', '').strip()
    if not key:
        return items[:5]
    presented = [{'id': item['id'], 'title': item['title'], 'source': item['source'], 'snippet': item['summary'][:220]}
                 for item in items[:18]]
    try:
        candidates = complete(SUMMARY + format_lessons("digest"), json.dumps(presented, ensure_ascii=False),
                              key=key, model=selected_model("RADAR_DIGEST_MODEL", "free"), max_tokens=700,
                              temperature=0.2, timeout=45, title="AI Tech Radar")
        by_id = {i['id']: i for i in items}
        selected, used = [], set()
        for c in candidates:
            if not isinstance(c, dict) or c.get('id') not in by_id or c['id'] in used:
                continue
            article = dict(by_id[c['id']])
            desc = clean(c.get('why') if isinstance(c.get('why'), str) else '', 200)
            if desc and len(desc) <= 165 and not ('http://' in desc or 'https://' in desc):
                article['ai_summary'] = desc
            selected.append(article)
            used.add(article['id'])
            if len(selected) == 5:
                break
        if len(selected) >= 2:
            logging.info('AI refinement successful: %d stories', len(selected))
            return balanced_sources(
                selected + [i for i in items if i['id'] not in used], len(selected)
            )
        logging.warning('AI returned insufficient usable IDs, using deterministic fallback')
    except Exception as exc:
        logging.warning('Summary model unavailable (%s), using deterministic digest', type(exc).__name__)
    return balanced_sources(items, 5)


def fallback_summary(item: dict) -> str:
    summary = item.get('summary') or ''
    if item.get('source') == 'Hacker News' and (
        'Article URL:' in summary or 'Comments URL:' in summary
    ):
        # HN RSS often contains link/score metadata, not a news synopsis.
        return 'Community-submitted article; open the original source for the full context.'
    if summary:
        return shorten_sentence(summary)
    return f"Reported by {item['source']}; open the original article for details."


def render_news_report(
    items: list[dict], now: datetime, test_mode: bool, partial: bool,
) -> tuple[str, list[dict]]:
    """Return Telegram-safe HTML and exactly the articles included in it.

    Reserve space for references instead of truncating markup or source URLs.
    Telegram's 4096-character cap applies after HTML entity parsing; a
    conservative 3800-character raw HTML budget avoids ambiguity.
    """
    for count in range(min(5, len(items)), -1, -1):
        included = items[:count]
        issued = report_timestamp(now)
        run_id = os.getenv('GITHUB_RUN_ID', '')
        header = [
            '🗞 <b>AI & TECH RADAR</b>',
            '<b>Intelligence briefing</b> · Every 3 hours',
            f'<b>Issued:</b> <code>{issued}</code> (UTC+07:00)',
            f'<b>Stories:</b> {len(included)}',
        ]
        if run_id.isdecimal():
            header.append(f'<b>Run record:</b> <code>{run_id}</code>')
        if test_mode:
            header.append('🧪 <i>TEST RUN — previously reported stories may appear</i>')
        if partial:
            header.append('⚠️ <i>Partial feed coverage — some sources unavailable</i>')

        story_lines = []
        references = []
        for idx, item in enumerate(included, start=1):
            original_url = normalize_url(str(item.get('url') or ''))
            if not original_url:
                raise ValueError('Selected article has an invalid reference URL')
            title = html.escape(clean(str(item.get('title') or ''), 105), quote=False)
            source = html.escape(clean(str(item.get('source') or 'Unknown source'), 50), quote=False)
            brief = html.escape(
                shorten_sentence(item.get('ai_summary') or fallback_summary(item), 145),
                quote=False,
            )
            published = report_timestamp(item.get('published'))
            story_lines.extend([
                '',
                f'<b>{idx:02d} | {title}</b>',
                brief,
                f'🕒 <b>Published (feed):</b> {published}',
                f'🏷 <b>Source:</b> {source} · <b>Ref:</b> [{idx}]',
            ])
            link = html.escape(original_url, quote=True)
            references.append(
                f'[{idx}] <a href="{link}">{source} · Original article ↗</a>'
            )

        if references:
            story_lines.extend(['', '📚 <b>REFERENCES</b>', *references])
        else:
            story_lines.extend(['', 'No qualifying headlines in this test window.'])
        footer = [
            '',
            '<i>All timestamps: Cambodia ICT (UTC+07:00). '
            'Publication times come from source-feed metadata.</i>',
        ]
        message = '\n'.join([*header, *story_lines, *footer])
        if len(message) <= 3800:
            return message, included
        if count == 1:
            raise ValueError('A single original reference URL exceeds Telegram message limit')
    raise ValueError('Unable to format Telegram briefing')


def build_message(items: list[dict], now: datetime, test_mode: bool, partial: bool) -> str:
    """Backward-compatible formatter used by unit tests and dry runs."""
    return render_news_report(items, now, test_mode, partial)[0]


def main() -> int:
    parser = report_parser(__doc__)
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    seen = read_seen_state(STATE_FILE)
    trending_seen = read_seen_state(TRENDING_STATE_FILE)
    batches, errors = fetch_sources(FEEDS.items(), fetch_feed)
    all_items = [item for batch in batches.values() for item in batch]
    if len(errors) == len(FEEDS):
        # The workflow-level failure notifier sends one operational alert.
        # Keep local and dry runs side-effect-free when all sources fail.
        logging.error('All news sources unavailable; workflow will report this failure')
        return 1
    # Exclude stories already delivered by the morning trending briefing.
    # Only technical deliveries are written to the technical state file.
    seen_across_reports = {**trending_seen, **seen} if not args.test_mode else seen
    candidates = select_items(all_items, seen_across_reports, now, args.test_mode)
    if not candidates and not args.test_mode:
        logging.info('No new relevant articles; not sending Telegram notification')
        return 0
    selected = ai_summarize(candidates) if candidates else []
    if not selected and not args.test_mode:
        logging.info('AI returned no usable articles; skipping Telegram')
        return 0
    message, selected = render_news_report(selected, now, args.test_mode, bool(errors))
    OUTPUT_DIR.mkdir(exist_ok=True)
    (OUTPUT_DIR / 'latest.txt').write_text(message + '\n', encoding='utf-8')
    # Keep GitHub log and Actions summary informative, but never print secrets.
    print(message)
    if args.dry_run:
        return 0
    token = os.getenv('TELEGRAM_BOT_TOKEN', '').strip()
    private_chat = os.getenv('TELEGRAM_CHAT_ID', '').strip()
    channel = os.getenv('TELEGRAM_CHANNEL_ID', '').strip()
    if not token or not (channel or private_chat):
        logging.error('Configure TELEGRAM_BOT_TOKEN and a news delivery destination')
        return 2
    # Public channel receives news; the separate failure-alert workflow continues
    # to use TELEGRAM_CHAT_ID, keeping operational errors out of the channel.
    destination = channel or private_chat
    send_telegram(message, token, destination)
    logging.info('Telegram news delivery confirmed to %s', 'channel' if channel else 'private chat')
    if not args.test_mode:
        # Mark state only AFTER a successful Telegram send.
        for item in selected:
            seen[item['id']] = now.isoformat()
        expire_before = now - timedelta(days=60)
        seen = {k: v for k, v in seen.items() if (parse_datetime(v) or now) >= expire_before}
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        temp_file = STATE_FILE.with_suffix('.json.tmp')
        temp_file.write_text(json.dumps(seen, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        os.replace(temp_file, STATE_FILE)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        logging.exception('Fatal news radar error: %s', exc)
        sys.exit(1)

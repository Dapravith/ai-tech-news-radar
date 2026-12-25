"""Publish reviewed scheduled stories and keep manual checks private."""
import argparse
import logging
import os
from pathlib import Path

from src.agent.private_trends import run
from src.api.radar_bot import Bot


def deliver(path, *, publish=False):
    token = os.getenv("RADAR_BOT_TOKEN", "").strip()
    if not token or token == os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        raise ValueError("Configure a dedicated RADAR_BOT_TOKEN")
    owner = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    bot = Bot(token, owner)
    run(path, send=True, review=bot.publish if publish else bot.review, public=publish,
        morning=bot.morning if publish else None)
    if bot.receipt_failed:
        raise RuntimeError("Public post saved but owner receipt failed. Do not repost.")
    return bot.drafts


def main():
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    count = deliver(args.state, publish=args.publish)
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as outputs:
            print(f'drafts={count}', file=outputs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

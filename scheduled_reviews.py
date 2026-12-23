"""Deliver reviewed stories to the owner without consuming Telegram updates."""
import argparse
import logging
import os
from pathlib import Path

from private_trends import run
from radar_bot import Bot


def deliver(path):
    token = os.getenv("RADAR_BOT_TOKEN", "").strip()
    if not token or token == os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        raise ValueError("Configure a dedicated RADAR_BOT_TOKEN")
    owner = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    bot = Bot(token, owner)
    # Scheduling can only create private drafts. The command listener is the
    # sole consumer of approval callbacks and verifies the owner and signature.
    run(path, send=True, review=bot.review)
    return bot.drafts


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    count = deliver(parser.parse_args().state)
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as outputs:
            print(f'drafts={count}', file=outputs)

"""Common options for scheduled reports."""
import argparse
import logging
from pathlib import Path


def report_parser(description, *, merge=False):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--dry-run", action="store_true", help="Preview without sending or updating history")
    parser.add_argument("--test-mode", action="store_true", help="Use test mode without updating delivery history")
    if merge:
        parser.add_argument("--merge-state", type=Path, metavar="SNAPSHOT")
    return parser

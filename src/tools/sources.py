"""Read the checked-in publisher lists from the repository data directory."""
import json
import logging
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"


def load_data(filename):
    return json.loads((DATA / filename).read_text(encoding="utf-8"))


def fetch_sources(sources, fetch):
    """Keep successful empty feeds separate from publishers that failed."""
    batches, failed = {}, []
    for name, url in sources:
        try:
            batches[name] = fetch(name, url)
            logging.info("%s: %d entries", name, len(batches[name]))
        except Exception as error:
            failed.append(name)
            logging.warning("%s unavailable (%s)", name, type(error).__name__)
    return batches, failed

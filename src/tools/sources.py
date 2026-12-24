"""Read the checked-in publisher lists from the repository data directory."""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"


def load_data(filename):
    return json.loads((DATA / filename).read_text(encoding="utf-8"))

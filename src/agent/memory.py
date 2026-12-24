"""Local delivery history. Missing files start empty. Invalid files stop the run."""
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read_state(path, *sections):
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {key: {} for key in sections}
    if not isinstance(state, dict) or any(not isinstance(state.get(key), dict) for key in sections):
        raise ValueError(f"Invalid delivery state in {path}")
    return state


def save_state(state, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def merge_history(current, snapshot):
    """A delayed runner must never move the last delivery backwards."""
    merged = current.copy()
    for key, value in snapshot.items():
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            raise ValueError("Delivery timestamps must include the timezone")
        if key not in merged or stamp > datetime.fromisoformat(merged[key]):
            merged[key] = value
    return merged


if __name__ == "__main__":
    # The two daily reports store flat maps of story IDs to timestamps.
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--merge-state", type=Path, required=True)
    snapshot = parser.parse_args().merge_state
    if snapshot.name not in ("seen.json", "trending_seen.json"):
        parser.error("Expected a daily news or trending snapshot")
    destination = ROOT / "state" / snapshot.name
    if not destination.is_file() or not snapshot.is_file():
        parser.error("Both delivery histories must exist")
    save_state(merge_history(read_state(destination), read_state(snapshot)), destination)

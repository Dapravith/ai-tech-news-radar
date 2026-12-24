"""Local delivery history. Missing files start empty. Invalid files stop the run."""
import json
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

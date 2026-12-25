"""Persistent owner lessons remembered by AI agents across prompt runs."""
from datetime import datetime, timezone

from src.agent.memory import ROOT, read_state, save_state

LESSONS_PATH = ROOT / "state" / "lessons.json"
SCOPES = frozenset({"all", "khmer", "digest"})
MAX_LESSONS = 20
MAX_CHARS = 280


def load_lessons(path=None):
    target = LESSONS_PATH if path is None else path
    state = read_state(target)
    if not state:
        return []
    items = state.get("lessons")
    if not isinstance(items, list):
        raise ValueError(f"Invalid lessons list in {target}")
    for entry in items:
        if (not isinstance(entry, dict) or not isinstance(entry.get("id"), str)
                or not isinstance(entry.get("text"), str) or entry.get("scope") not in SCOPES):
            raise ValueError(f"Invalid lesson entry in {target}")
    return items


def add_lesson(text, *, scope="all", path=None):
    target = LESSONS_PATH if path is None else path
    if scope not in SCOPES:
        raise ValueError(f"Scope must be one of: {', '.join(sorted(SCOPES))}")
    cleaned = " ".join((text or "").split())
    if not cleaned:
        raise ValueError("Lesson text cannot be empty")
    if len(cleaned) > MAX_CHARS:
        raise ValueError(f"Lesson text must be at most {MAX_CHARS} characters")
    items = load_lessons(target)
    if len(items) >= MAX_LESSONS:
        raise ValueError(f"Maximum of {MAX_LESSONS} lessons reached; forget one first")
    for existing in items:
        if existing["text"].casefold() == cleaned.casefold() and existing["scope"] == scope:
            return existing
    used = {int(entry["id"][1:]) for entry in items if entry["id"].startswith("L") and entry["id"][1:].isdigit()}
    next_id = f"L{max(used, default=0) + 1}"
    entry = {
        "id": next_id,
        "text": cleaned,
        "scope": scope,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    save_state({"lessons": [*items, entry]}, target)
    return entry


def remove_lesson(lesson_id, *, path=None):
    target_path = LESSONS_PATH if path is None else path
    target = (lesson_id or "").strip().upper()
    items = load_lessons(target_path)
    remaining = [entry for entry in items if entry["id"].upper() != target]
    if len(remaining) == len(items):
        return False
    save_state({"lessons": remaining}, target_path)
    return True


def format_lessons(scope="all", *, path=None):
    """Render saved lessons as prompt guidance that cannot override evidence rules."""
    items = [entry["text"] for entry in load_lessons(path) if entry["scope"] in ("all", scope)]
    if not items:
        return ""
    lines = "\n".join(f"- {item}" for item in items)
    return (
        "\nOwner lessons to remember (apply unless they conflict with source evidence rules):\n"
        f"{lines}\n"
    )

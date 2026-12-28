"""Record each agent run: exit code, duration, model calls and quality gate pass rates."""
import json
import threading

# Process-wide rather than a context variable: agents call models from
# ThreadPoolExecutor workers, which do not inherit the caller's context.
_lock = threading.Lock()
_record = None


def start():
    global _record
    with _lock:
        _record = {"model_calls": [], "quality_gates": []}


def stop():
    global _record
    with _lock:
        record, _record = _record or {"model_calls": [], "quality_gates": []}, None
    return record


def record_model_call(model, seconds, usage, error):
    """Store counts and identifiers only; prompts and replies can contain unpublished drafts."""
    call = {"model": model, "seconds": round(seconds, 3)}
    if isinstance(usage, dict):
        for key in ("prompt_tokens", "completion_tokens"):
            if isinstance(usage.get(key), int):
                call[key] = usage[key]
    if error:
        call["error"] = error
    _append("model_calls", call)


def count(field, value=1):
    """Aggregate scheduled-run events without retaining article or chat data."""
    with _lock:
        if _record is not None:
            metrics = _record.setdefault("metrics", {})
            metrics[field] = metrics.get(field, 0) + value


def record_gate(stage, model, passed, total):
    _append("quality_gates", {"stage": stage, "model": model, "passed": passed, "total": total,
                              "pass_rate": round(passed / total, 3) if total else None})


def _append(section, entry):
    with _lock:
        if _record is not None:
            _record[section].append(entry)


def save(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")

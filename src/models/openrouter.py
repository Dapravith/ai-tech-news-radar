"""Shared OpenRouter client for structured news responses."""
import json
import os
import re
from urllib.request import Request, urlopen


PRESETS = {
    "claude": "anthropic/claude-sonnet-4.6",
    "chatgpt": "openai/gpt-4.1-mini",
    "gemini": "google/gemini-3.5-flash",
    "free": "openrouter/free",
}


def selected_model(variable, default):
    """Resolve a friendly preset or preserve an explicit OpenRouter model ID."""
    name = os.getenv(variable, "").strip() or default
    if name.casefold() in PRESETS:
        return PRESETS[name.casefold()]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9][a-zA-Z0-9_.:+-]*", name):
        raise ValueError(f"Use a preset or provider/model ID for {variable}")
    return name


def complete(system, user, *, key, model, max_tokens, temperature=0, timeout=40, title=None, strict=False):
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if title:
        headers["X-Title"] = title
    payload = {
        "model": model, "temperature": temperature, "max_tokens": max_tokens,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    if model == PRESETS["gemini"]:
        payload["response_format"] = {"type": "json_object"}
        payload["reasoning"] = {"effort": "low"}
    request = Request("https://openrouter.ai/api/v1/chat/completions",
                      data=json.dumps(payload).encode(), headers=headers)
    with urlopen(request, timeout=timeout) as response:
        return parse_ai_response(json.load(response), strict=strict)


def unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Ambiguous model fields")
    return data


def parse_ai_response(result: dict, *, strict=False) -> list[dict]:
    """Parse structured model output; never trust model-provided article IDs."""
    if not isinstance(result, dict):
        raise ValueError('OpenRouter returned an invalid response')
    choices = result.get('choices')
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError('OpenRouter returned no choices')
    if strict and (len(choices) != 1 or choices[0].get("finish_reason", "stop") != "stop"
                   or "error" in result or "error" in choices[0]):
        raise ValueError("Incomplete or ambiguous model response")
    message = choices[0].get('message') or {}
    if strict and isinstance(message, dict) and message.get("refusal"):
        raise ValueError("Model declined review")
    content = message.get('content') if isinstance(message, dict) else None
    if isinstance(content, list):
        content = ''.join(
            part.get('text') or '' for part in content
            if isinstance(part, dict) and isinstance(part.get('text'), str)
        )
    if not isinstance(content, str) or not content.strip():
        raise ValueError('OpenRouter returned empty model content')
    if strict:
        # Never salvage an approval from a partial response or a second verdict.
        fenced = re.fullmatch(r'\s*```(?:json)?\s*(.+?)\s*```\s*', content, re.I | re.S)
        parsed = json.loads(fenced[1] if fenced else content, object_pairs_hook=unique_fields)
        if isinstance(parsed, dict) and set(parsed) == {"items"}:
            parsed = parsed["items"]
        if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
            raise ValueError("Expected one complete items list")
        return parsed
    # Support fenced JSON, preambles and extra model text without accepting
    # instructions or unstructured claims as article summaries.
    decoder = json.JSONDecoder()
    for pos, char in enumerate(content):
        if char not in '{[':
            continue
        try:
            parsed, _ = decoder.raw_decode(content[pos:])
        except json.JSONDecodeError:
            continue
        candidates = parsed.get('items') if isinstance(parsed, dict) else parsed
        if isinstance(candidates, list):
            return candidates
    raise ValueError('OpenRouter response does not contain a JSON items list')

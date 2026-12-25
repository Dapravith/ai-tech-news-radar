"""Shared OpenRouter client for structured news responses."""
import json
import os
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
    provider, _, model = name.partition("/")
    if not provider or not model or any(char.isspace() for char in name):
        raise ValueError(f"Use a preset or provider/model ID for {variable}")
    return name


def complete(system, user, *, key, model, max_tokens, temperature=0, timeout=40, title=None):
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if title:
        headers["X-Title"] = title
    payload = {
        "model": model, "temperature": temperature, "max_tokens": max_tokens,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
    }
    request = Request("https://openrouter.ai/api/v1/chat/completions",
                      data=json.dumps(payload).encode(), headers=headers)
    with urlopen(request, timeout=timeout) as response:
        return parse_ai_response(json.load(response))


def parse_ai_response(result: dict) -> list[dict]:
    """Parse structured model output; never trust model-provided article IDs."""
    if not isinstance(result, dict):
        raise ValueError('OpenRouter returned an invalid response')
    choices = result.get('choices')
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError('OpenRouter returned no choices')
    message = choices[0].get('message') or {}
    content = message.get('content') if isinstance(message, dict) else None
    if isinstance(content, list):
        content = ''.join(
            part.get('text') or '' for part in content
            if isinstance(part, dict) and isinstance(part.get('text'), str)
        )
    if not isinstance(content, str) or not content.strip():
        raise ValueError('OpenRouter returned empty model content')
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

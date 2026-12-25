"""Shared OpenRouter client for structured news responses."""
import http.client
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from src.harness.trace import record_model_call


PRESETS = {
    "claude": "anthropic/claude-sonnet-4.6",
    "claude-sonnet": "anthropic/claude-sonnet-5.6",
    "claude-opus": "anthropic/claude-opus-5.6",
    "chatgpt": "openai/gpt-4.1-mini",
    "codex": "openai/gpt-5.3-codex",
    "gemini": "google/gemini-3.5-flash",
    "gemini-pro": "google/gemini-4-argon",
    "free": "openrouter/free",
}
ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
ATTEMPTS = 3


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
    }
    body = json.dumps(payload).encode()
    started = time.monotonic()
    usage, error = {}, None
    try:
        result = post(body, headers, timeout)
        usage = result.get("usage") if isinstance(result, dict) else {}
        return parse_ai_response(result)
    except Exception as exc:
        error = type(exc).__name__
        raise
    finally:
        record_model_call(model, time.monotonic() - started, usage, error)


def post(body, headers, timeout):
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urlopen(Request(ENDPOINT, data=body, headers=headers), timeout=timeout) as response:
                return json.load(response)
        except (URLError, ConnectionError, http.client.HTTPException) as error:
            if isinstance(error, HTTPError):
                error.close()
            if attempt == ATTEMPTS or not transient(error):
                raise
            time.sleep(2 ** attempt)


def transient(error):
    """Retry rate limits, gateway errors and dropped connections, never a timeout.

    A slow model is retried by the next scheduled run instead of multiplying this job's runtime.
    """
    if isinstance(error, TimeoutError):
        return False
    if isinstance(error, HTTPError):
        return error.code in RETRY_STATUS
    if isinstance(error, URLError):
        return not isinstance(error.reason, TimeoutError)
    return True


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

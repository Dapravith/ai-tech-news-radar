"""Direct editorial providers. Each invocation receives only its own credential."""
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener

from src.harness.trace import record_model_call
from src.models.openrouter import parse_ai_response

KEYS = {'gemini': 'GEMINI_API_KEY', 'claude-code': 'ANTHROPIC_API_KEY',
        'codex': 'CODEX_API_KEY', 'openrouter': 'OPENROUTER_API_KEY'}
DEFAULTS = {'gemini': 'gemini-3.6-flash', 'claude-code': 'sonnet', 'codex': 'default'}


def provider(role=''):
    primary = os.getenv('RADAR_PROVIDER', '').strip() or 'openrouter'
    name = os.getenv(f'RADAR_{role}_PROVIDER', '').strip() if role else ''
    value = (name or primary).lower()
    if value not in KEYS:
        raise ValueError('Invalid news provider')
    return value


def model_name(name):
    variable = name.upper().replace('-', '_') + '_MODEL'
    value = os.getenv(variable, '').strip() or DEFAULTS[name]
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}', value):
        raise ValueError(f'Invalid {variable}')
    return name + ':' + value


def route_provider(model_id):
    # OpenRouter IDs are vendor/model. Direct IDs are provider:model.
    return 'openrouter' if '/' in model_id else model_id.split(':', 1)[0]


def check_config(model_id):
    name = route_provider(model_id)
    key = KEYS[name]
    if not os.getenv(key, '').strip():
        logging.error("Missing provider secret %s", key)
        raise ValueError(f'Missing {key}')
    binary = {'claude-code': 'claude', 'codex': 'codex'}.get(name)
    if binary and not shutil.which(binary):
        logging.error("Missing provider executable %s", binary)
        raise ValueError(f'Missing {binary} executable')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def gemini(model, key, system, user):
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
    body = {'systemInstruction': {'parts': [{'text': system}]},
            'contents': [{'role': 'user', 'parts': [{'text': user}]}],
            'generationConfig': {'responseMimeType': 'application/json', 'maxOutputTokens': 8192}}
    request = Request(url, data=json.dumps(body).encode(),
                      headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
    with build_opener(NoRedirect).open(request, timeout=40) as response:
        result = json.load(response)
    candidates = result.get('candidates', [])
    if len(candidates) != 1 or candidates[0].get('finishReason') != 'STOP' or 'error' in result:
        raise ValueError('Incomplete Gemini response')
    parts = candidates[0]['content']['parts']
    return ''.join(part['text'] for part in parts if not part.get('thought'))


def cli(name, model, key, system, user):
    with tempfile.TemporaryDirectory() as folder:
        env = {'PATH': os.environ['PATH'], 'HOME': folder, KEYS[name]: key}
        if name == 'claude-code':
            command = ['claude', '-p', '--bare', '--tools', '', '--no-session-persistence',
                       '--max-turns', '1', '--model', model, '--output-format', 'json']
        else:
            env['CODEX_HOME'] = folder
            command = ['codex', 'exec', '--ephemeral', '--skip-git-repo-check',
                       '--sandbox', 'read-only', '--disable', 'shell_tool',
                       '-c', 'web_search="disabled"', '-c', 'shell_environment_policy.inherit="none"',
                       '--output-last-message', 'answer.json']
            if model != 'default':
                command.extend(['--model', model])
            command.append('-')
        result = subprocess.run(command, input=system + '\n\n' + user, encoding='utf-8',
                                cwd=folder, env=env, capture_output=True, timeout=60, check=True)
        if name == 'codex':
            return Path(folder, 'answer.json').read_text(encoding='utf-8')
        reply = json.loads(result.stdout)
        if reply.get('is_error') is not False or reply.get('subtype') != 'success':
            raise ValueError('Claude Code did not complete')
        return reply['result']


def complete(model_id, system, user):
    name, model = model_id.split(':', 1)
    key = os.getenv(KEYS[name], '').strip()
    if not key:
        raise ValueError(f'Missing {KEYS[name]}')
    started, error = time.monotonic(), None
    try:
        text = gemini(model, key, system, user) if name == 'gemini' else cli(name, model, key, system, user)
        return parse_ai_response({'choices': [{'message': {'content': text}}]}, strict=True)
    except Exception as exc:
        error = type(exc).__name__
        raise
    finally:
        record_model_call(model_id, time.monotonic() - started, {}, error)

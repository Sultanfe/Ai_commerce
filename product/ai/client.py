import contextvars
import json
import logging
import re
import time
from contextlib import contextmanager
from urllib.parse import quote

import requests
from django.conf import settings


logger = logging.getLogger(__name__)
_mock_handlers = {}
_active_mock_handler = contextvars.ContextVar("active_mock_handler", default=None)


class AIUnavailable(Exception):
    pass


class AIInvalidOutput(Exception):
    pass


def register_mock_handler(name, handler):
    _mock_handlers[name] = handler


@contextmanager
def use_mock_handler(name):
    token = _active_mock_handler.set(name)
    try:
        yield
    finally:
        _active_mock_handler.reset(token)


def _provider():
    provider = settings.AI_PROVIDER
    if provider == "mock":
        return "mock"
    if provider == "openai" and settings.OPENAI_API_KEY:
        return "openai"
    if provider == "gemini" and settings.GEMINI_API_KEY:
        return "gemini"
    if provider == "anthropic" and settings.ANTHROPIC_API_KEY:
        return "anthropic"
    if provider in {"openai", "gemini", "anthropic"}:
        logger.warning("AI provider %s has no API key; using mock provider.", provider)
        return "mock"
    raise AIUnavailable("Unsupported AI provider configuration.")


def _mock_result(system, user, json_mode):
    handler = _mock_handlers.get(_active_mock_handler.get())
    if handler:
        result = handler(system, user)
        return json.dumps(result, ensure_ascii=False) if isinstance(result, dict) else str(result)
    return "{}" if json_mode else "Mock AI draft. Review and edit before using."


def _request_text(provider, system, user, json_mode):
    if provider == "openai":
        url = "https://api.openai.com/v1/chat/completions"
        params = None
        payload = {
            "model": settings.AI_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
        }
    elif provider == "gemini":
        model = quote(settings.AI_MODEL, safe="-_.")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        params = {"key": settings.GEMINI_API_KEY}
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"parts": [{"text": user}]}],
        }
        if json_mode:
            payload["generationConfig"] = {"responseMimeType": "application/json"}
        headers = {"Content-Type": "application/json"}
    else:
        url = "https://api.anthropic.com/v1/messages"
        params = None
        payload = {
            "model": settings.AI_MODEL,
            "max_tokens": 1024,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        headers = {
            "Content-Type": "application/json",
            "x-api-key": settings.ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
        }

    for attempt in range(2):
        try:
            response = requests.post(url, params=params, headers=headers, json=payload, timeout=15)
            response.raise_for_status()
            body = response.json()
            if provider == "openai":
                return body["choices"][0]["message"]["content"]
            if provider == "gemini":
                parts = body["candidates"][0]["content"]["parts"]
                return "".join(part["text"] for part in parts if isinstance(part.get("text"), str))
            return "".join(
                block["text"] for block in body["content"]
                if block.get("type") == "text" and isinstance(block.get("text"), str)
            )
        except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as exc:
            if attempt == 0:
                time.sleep(0.25)
                continue
            logger.warning("AI provider %s failed (%s).", provider, type(exc).__name__)
            raise AIUnavailable(f"{provider} could not provide a response.") from exc


def generate_text(system, user):
    provider = _provider()
    if provider == "mock":
        return _mock_result(system, user, json_mode=False)
    return _request_text(provider, system, user, json_mode=False)


def generate_json(system, user):
    provider = _provider()
    if provider == "mock":
        output = _mock_result(system, user, json_mode=True)
    else:
        output = _request_text(provider, system, user, json_mode=True)

    stripped = output.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", stripped, re.DOTALL | re.IGNORECASE)
    if fenced:
        stripped = fenced.group(1).strip()
    try:
        result = json.loads(stripped)
    except (json.JSONDecodeError, TypeError) as exc:
        raise AIInvalidOutput("AI response was not valid JSON.") from exc
    if not isinstance(result, dict):
        raise AIInvalidOutput("AI JSON response must be an object.")
    return result

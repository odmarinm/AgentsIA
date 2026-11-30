"""Exploratory HTTP probe: lets an agent observe the REAL behavior of the API.

Swagger documents what the API should do; the probe shows what it actually does.
Requests are restricted to the BASE_URL from .env.
"""
import json
from typing import Any

import requests

from src.config.settings import get_settings

ALLOWED_METHODS = {"GET", "POST", "PUT", "DELETE"}
MAX_BODY_CHARS = 4000


def probe(method: str, path: str, body: Any = None) -> dict[str, Any]:
    settings = get_settings()
    method = method.upper()
    if method not in ALLOWED_METHODS:
        raise ValueError(f"Method {method} not allowed. Allowed: {sorted(ALLOWED_METHODS)}")
    if not path.startswith("/") or "://" in path:
        raise ValueError("`path` must be relative to BASE_URL and start with '/', e.g. '/store/order/1'.")

    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if settings.api_key:
        headers["api_key"] = settings.api_key
    response = requests.request(
        method, f"{settings.base_url}{path}", json=body, headers=headers, timeout=settings.timeout
    )
    try:
        response_body: Any = response.json()
    except ValueError:
        response_body = response.text
    text = json.dumps(response_body, ensure_ascii=False) if not isinstance(response_body, str) else response_body
    return {
        "request": f"{method} {settings.base_url}{path}",
        "status_code": response.status_code,
        "content_type": response.headers.get("Content-Type", ""),
        "body": text[:MAX_BODY_CHARS] + ("... (truncated)" if len(text) > MAX_BODY_CHARS else ""),
    }

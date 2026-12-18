"""Loopback Hub SSO verification client against local service-hub (:8888)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HUB_SSO_COOKIE_NAME = "service_hub_session"
DEFAULT_HUB_SSO_URL = "http://127.0.0.1:8888/api/sso/verify"
DEFAULT_HUB_SSO_KEY_FILE = Path("/home/cuong/service-hub/data/sso_internal.key")
DEFAULT_HUB_PORT = 8888


def _read_internal_key() -> str:
    key_file = Path(os.environ.get("HUB_SSO_KEY_FILE", str(DEFAULT_HUB_SSO_KEY_FILE)))
    if not key_file.is_file():
        return ""
    try:
        return key_file.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def verify_hub_sso(cookie_val: str | None, app_id: str, *, timeout: float = 1.5) -> dict[str, Any]:
    """Query local service-hub SSO introspection endpoint (fail-closed on errors)."""
    hub_port = int(os.environ.get("HUB_SSO_PORT", str(DEFAULT_HUB_PORT)))
    fallback = {
        "app_id": app_id,
        "sso_enabled": False,
        "authenticated": False,
        "username": None,
        "csrf_token": None,
        "totp_enabled": False,
        "totp_verified": False,
        "hub_port": hub_port,
    }
    if os.environ.get("HUB_SSO_DISABLE", "0").strip().lower() in ("1", "true", "yes"):
        return fallback
    key = _read_internal_key()
    if not key:
        return fallback
    url = os.environ.get("HUB_SSO_VERIFY_URL", DEFAULT_HUB_SSO_URL).strip() or DEFAULT_HUB_SSO_URL
    body = json.dumps({"cookie": cookie_val or "", "app_id": app_id}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-SSO-Internal-Key": key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return fallback
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict):
                return {**fallback, **data}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return fallback
    return fallback

"""Telegram Mini App initData va bot API sirini tekshirish."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

from django.conf import settings

from .shashka_service import ShashkaError


def bot_authorized(request) -> bool:
    secret = getattr(settings, "BOT_API_SECRET", "") or ""
    got = request.headers.get("X-Bot-Secret", "")
    if not secret or not got or len(got) != len(secret):
        return False
    return hmac.compare_digest(got, secret)


def read_telegram_user(request) -> dict:
    token = getattr(settings, "TELEGRAM_BOT_TOKEN", "") or ""
    if not token:
        raise ShashkaError("Shashka hozircha sozlanmagan.", "unconfigured", 503)
    init_data = request.headers.get("X-Telegram-Init-Data", "")
    if not init_data and request.body:
        try:
            payload = json.loads(request.body.decode() or "{}")
        except json.JSONDecodeError:
            payload = {}
        if isinstance(payload, dict):
            init_data = payload.get("init_data") or ""
    parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    received = parsed.pop("hash", None)
    if not received:
        raise ShashkaError("Telegram tasdig'i yo'q.", "unauthorized", 401)
    check = "\n".join(f"{key}={value}" for key, value in sorted(parsed.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    calculated = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated, received):
        raise ShashkaError("Telegram tasdig'i yaroqsiz.", "unauthorized", 401)
    try:
        auth_date = int(parsed.get("auth_date", "0"))
    except ValueError as exc:
        raise ShashkaError("Telegram tasdig'i yaroqsiz.", "unauthorized", 401) from exc
    now = int(time.time())
    if auth_date > now + 30 or now - auth_date > 24 * 60 * 60:
        raise ShashkaError("Sessiya eskirgan. Mini ilovani qayta oching.", "unauthorized", 401)
    try:
        user = json.loads(parsed.get("user") or "")
        user_id = int(user["id"])
    except (TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
        raise ShashkaError("Foydalanuvchi aniqlanmadi.", "unauthorized", 401) from exc
    if user_id <= 0 or user.get("is_bot"):
        raise ShashkaError("Bu hisob bilan o'ynab bo'lmaydi.", "unauthorized", 401)
    return user

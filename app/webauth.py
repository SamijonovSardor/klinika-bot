"""Telegram Mini App initData tekshiruvi.

https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
Mini App so'rovidagi foydalanuvchi ID'siga faqat imzo to'g'ri bo'lsa ishonamiz —
aks holda istalgan odam boshqa birovning nomidan yozila oladi.
"""
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

MAX_AGE_SEC = 24 * 3600


class InitDataError(Exception):
    pass


def validate_init_data(init_data: str, bot_token: str, max_age: int = MAX_AGE_SEC) -> dict:
    """To'g'ri bo'lsa Telegram foydalanuvchisini (dict) qaytaradi, aks holda InitDataError."""
    fields = dict(parse_qsl(init_data or "", keep_blank_values=True, strict_parsing=False))
    received_hash = fields.pop("hash", None)
    if not received_hash:
        raise InitDataError("hash yo'q")

    check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received_hash):
        raise InitDataError("imzo noto'g'ri")

    try:
        auth_date = int(fields.get("auth_date", "0"))
        user = json.loads(fields["user"])
        int(user["id"])
    except (ValueError, KeyError, TypeError):
        raise InitDataError("maydonlar noto'g'ri")
    if time.time() - auth_date > max_age:
        raise InitDataError("eskirgan")
    return user

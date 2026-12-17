"""Ishga tushirish: docker compose run --rm -v ./tests:/app/tests bot python -m unittest discover -s tests -v"""
import hashlib
import hmac
import json
import time
import unittest
from urllib.parse import urlencode

from app.booking import normalize_phone
from app.webauth import InitDataError, validate_init_data

TOKEN = "123456:TEST-token"


def make_init_data(user: dict, token: str = TOKEN, auth_date: int | None = None) -> str:
    fields = {"auth_date": str(auth_date or int(time.time())), "query_id": "AAH", "user": json.dumps(user)}
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class InitDataTest(unittest.TestCase):
    def test_valid(self):
        user = validate_init_data(make_init_data({"id": 42, "first_name": "Ali"}), TOKEN)
        self.assertEqual(user["id"], 42)

    def test_wrong_token(self):
        with self.assertRaises(InitDataError):
            validate_init_data(make_init_data({"id": 42}, token="999:other"), TOKEN)

    def test_tampered_user(self):
        data = make_init_data({"id": 42}).replace("42", "43")
        with self.assertRaises(InitDataError):
            validate_init_data(data, TOKEN)

    def test_expired(self):
        old = int(time.time()) - 2 * 24 * 3600
        with self.assertRaises(InitDataError):
            validate_init_data(make_init_data({"id": 42}, auth_date=old), TOKEN)

    def test_empty(self):
        with self.assertRaises(InitDataError):
            validate_init_data("", TOKEN)


class PhoneTest(unittest.TestCase):
    def test_formats(self):
        for raw in ["+998 90 123 45 67", "998901234567", "90 123-45-67", "(90) 1234567"]:
            self.assertEqual(normalize_phone(raw), "+998901234567", raw)

    def test_invalid(self):
        for raw in ["", "12345", "+7 912 345 67 89", "abc"]:
            self.assertIsNone(normalize_phone(raw), raw)


if __name__ == "__main__":
    unittest.main()

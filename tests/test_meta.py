import asyncio
import hashlib
import json
import unittest
from dataclasses import replace

import httpx

from app.config import Config
from app.meta import MetaCAPI, build_event, event_id_for, hash_phone

BOOKING = {
    "id": 7, "tg_id": 123456789, "name": "Ali Valiyev", "phone": "+998901234567",
    "service_name": "EKG", "price": 80000, "channel": "miniapp",
}
CFG = Config(
    bot_token="t", admin_chat_id=None, llm_provider="gemini", gemini_api_key="k",
    gemini_model="m", gemini_fallback_model="", ollama_url="", ollama_model="", db_path=":memory:",
    domain="example.test", meta_pixel_id="111", meta_capi_token="SECRET", meta_test_event_code="TEST1",
    meta_api_version="v24.0", meta_currency="UZS",
)


class FakeDB:
    def __init__(self):
        self.status = None

    async def set_capi_status(self, booking_id, status, detail=""):
        self.status = (booking_id, status, detail)


class BuildEventTest(unittest.TestCase):
    def test_phone_hash_is_digits_with_country_code(self):
        self.assertEqual(hash_phone("+998 90 123 45 67"), hashlib.sha256(b"998901234567").hexdigest())

    def test_event_has_no_raw_personal_data(self):
        ev = build_event(BOOKING, {"ip": "1.2.3.4", "ua": "UA", "url": "https://x/app"}, "UZS", now=1)
        raw = json.dumps(ev)
        for secret in ("998901234567", "Ali", "123456789"):
            self.assertNotIn(secret, raw)
        self.assertEqual(ev["event_name"], "Schedule")
        self.assertEqual(ev["event_id"], event_id_for(7))
        self.assertEqual(ev["action_source"], "website")
        self.assertEqual(ev["custom_data"], {"value": 80000, "currency": "UZS", "content_name": "EKG",
                                             "content_category": "clinic_appointment"})
        self.assertEqual(ev["user_data"]["client_ip_address"], "1.2.3.4")

    def test_chat_channel(self):
        ev = build_event({**BOOKING, "channel": "chat"}, None, "UZS")
        self.assertEqual(ev["action_source"], "chat")
        self.assertNotIn("event_source_url", ev)


class SendTest(unittest.TestCase):
    def _run(self, handler, cfg=CFG):
        db = FakeDB()

        async def go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                await MetaCAPI(cfg, client, db).send(BOOKING)

        asyncio.run(go())
        return db.status

    def test_success_token_in_body_not_url(self):
        seen = {}

        def handler(request: httpx.Request):
            seen["url"] = str(request.url)
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"events_received": 1, "fbtrace_id": "abc"})

        status = self._run(handler)
        self.assertEqual(status, (7, "sent", "abc"))
        self.assertEqual(seen["url"], "https://graph.facebook.com/v24.0/111/events")
        self.assertEqual(seen["body"]["access_token"], "SECRET")
        self.assertEqual(seen["body"]["test_event_code"], "TEST1")

    def test_bad_token_no_retry(self):
        calls = []

        def handler(request):
            calls.append(1)
            return httpx.Response(400, json={"error": {"message": "Invalid OAuth access token"}})

        status = self._run(handler)
        self.assertEqual(status[1], "failed")
        self.assertEqual(len(calls), 1)

    def test_disabled_without_token(self):
        status = self._run(lambda r: httpx.Response(500), cfg=replace(CFG, meta_capi_token=""))
        self.assertEqual(status[1], "skipped")


if __name__ == "__main__":
    unittest.main()

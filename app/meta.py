"""Meta Conversions API: har bir yozilish → `Schedule` hodisasi.

- Telefon, Telegram ID, ism va mamlakat SHA-256 bilan xeshlanadi — ochiq holda Meta'ga ketmaydi.
- Mini App'dagi Pixel ham xuddi shu `event_id` bilan `Schedule` yuboradi: Meta ikkalasini
  bitta hodisa deb hisoblaydi (deduplication), lekin brauzer bloklansa ham server hodisasi yetib boradi.
"""
import asyncio
import hashlib
import logging
import re
import time

import httpx

from .config import Config
from .db import DB

log = logging.getLogger(__name__)

RETRY_DELAYS = (0, 5, 30)  # soniya


def sha256(value: str) -> str:
    return hashlib.sha256(value.strip().lower().encode()).hexdigest()


def hash_phone(e164: str) -> str:
    """Meta talabi: faqat raqamlar, mamlakat kodi bilan, '+'siz: 998901234567."""
    return sha256(re.sub(r"\D", "", e164))


def event_id_for(booking_id: int) -> str:
    return f"booking-{booking_id}"


def build_event(b: dict, ctx: dict | None, currency: str, now: int | None = None) -> dict:
    ctx = ctx or {}
    user_data = {
        "ph": [hash_phone(b["phone"])],
        "external_id": [sha256(str(b["tg_id"]))],
        "country": [sha256("uz")],
    }
    first_name = (b.get("name") or "").split(" ")[0]
    if first_name:
        user_data["fn"] = [sha256(first_name)]
    # Brauzer ma'lumotlari Meta talabiga ko'ra xeshlanmaydi.
    for key, ctx_key in (("client_ip_address", "ip"), ("client_user_agent", "ua"), ("fbp", "fbp"), ("fbc", "fbc")):
        if ctx.get(ctx_key):
            user_data[key] = ctx[ctx_key]

    event = {
        "event_name": "Schedule",
        "event_time": now or int(time.time()),
        "event_id": event_id_for(b["id"]),
        "action_source": "website" if b["channel"] == "miniapp" else "chat",
        "user_data": user_data,
        "custom_data": {
            "value": b["price"],
            "currency": currency,
            "content_name": b["service_name"],
            "content_category": "clinic_appointment",
        },
    }
    if b["channel"] == "miniapp" and ctx.get("url"):
        event["event_source_url"] = ctx["url"]
    return event


class MetaCAPI:
    def __init__(self, cfg: Config, client: httpx.AsyncClient, db: DB):
        self.cfg, self.client, self.db = cfg, client, db
        self._tasks: set[asyncio.Task] = set()

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.meta_pixel_id and self.cfg.meta_capi_token)

    def schedule(self, booking: dict, ctx: dict | None = None) -> None:
        """Javobni kutmasdan fonda yuboradi — foydalanuvchi Meta'ni kutib qolmaydi."""
        task = asyncio.create_task(self.send(booking, ctx))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def send(self, booking: dict, ctx: dict | None = None) -> None:
        if not self.enabled:
            await self.db.set_capi_status(booking["id"], "skipped", "META_PIXEL_ID yoki META_CAPI_TOKEN yo'q")
            return

        url = f"https://graph.facebook.com/{self.cfg.meta_api_version}/{self.cfg.meta_pixel_id}/events"
        body = {
            "data": [build_event(booking, ctx, self.cfg.meta_currency)],
            "access_token": self.cfg.meta_capi_token,  # URL'da emas — loglarga tushmasin
        }
        if self.cfg.meta_test_event_code:
            body["test_event_code"] = self.cfg.meta_test_event_code

        error = ""
        for delay in RETRY_DELAYS:
            await asyncio.sleep(delay)
            try:
                r = await self.client.post(url, json=body, timeout=15)
            except httpx.HTTPError as e:
                error = f"tarmoq: {e!r}"
                continue
            if r.status_code == 200:
                data = r.json()
                log.info("CAPI Schedule yuborildi: booking #%s, events_received=%s",
                         booking["id"], data.get("events_received"))
                await self.db.set_capi_status(booking["id"], "sent", data.get("fbtrace_id", ""))
                return
            error = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code < 500 and r.status_code != 429:
                break  # token yoki ma'lumot xato — qayta urinish foyda bermaydi

        log.warning("CAPI yuborilmadi: booking #%s: %s", booking["id"], error)
        await self.db.set_capi_status(booking["id"], "failed", error)

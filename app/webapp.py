from pathlib import Path

from aiogram import Bot
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import booking as bk
from .config import Config
from .db import DB
from .meta import MetaCAPI, event_id_for
from .webauth import InitDataError, validate_init_data

STATIC = Path(__file__).resolve().parent / "static"


class OpenIn(BaseModel):
    init_data: str = Field(max_length=4096)


class BookingIn(OpenIn):
    service_id: int
    date: str = Field(max_length=10)
    time: str = Field(max_length=5)
    name: str = Field(max_length=100)
    phone: str = Field(max_length=30)
    fbp: str = Field("", max_length=200)   # Pixel cookie'lari — Meta moslashtirishi uchun
    fbc: str = Field("", max_length=500)


def create_app(db: DB, bot: Bot, cfg: Config, capi: MetaCAPI) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def telegram_user(init_data: str) -> dict:
        try:
            return validate_init_data(init_data, cfg.bot_token)
        except InitDataError:
            raise HTTPException(401, "Formani Telegram'dagi bot orqali oching.")

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.get("/app")
    async def mini_app():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/services")
    async def services():
        return [{"id": s["id"], "name": s["name_uz"], "price": s["price"], "duration": s["duration_min"]}
                for s in await db.services()]

    @app.get("/api/days")
    async def days():
        return [{"date": d.isoformat(), "label": bk.day_label(d)} for d in bk.available_days()]

    @app.get("/api/slots")
    async def slots(service_id: int, date: str):
        return {"times": await bk.free_slots(db, service_id, date)}

    @app.post("/api/open")
    async def form_opened(body: OpenIn):
        user = telegram_user(body.init_data)
        await db.log_event(int(user["id"]), "form_open")
        return {"ok": True}

    @app.get("/api/config")
    async def public_config():
        # Pixel ID ochiq ma'lumot (u baribir sahifa kodida ko'rinadi); token esa hech qachon.
        return {"pixel_id": cfg.meta_pixel_id or None, "currency": cfg.meta_currency}

    @app.post("/api/bookings")
    async def create(body: BookingIn, request: Request):
        user = telegram_user(body.init_data)
        meta_ctx = {
            "ip": request.client.host if request.client else None,
            "ua": request.headers.get("user-agent"),
            "fbp": body.fbp or None,
            "fbc": body.fbc or None,
            "url": cfg.webapp_url,
        }
        try:
            b = await bk.create_booking(
                db, bot, cfg, capi, tg_id=int(user["id"]), name=body.name, phone=body.phone,
                service_id=body.service_id, day=body.date, time=body.time, channel="miniapp",
                meta_ctx=meta_ctx,
            )
        except bk.BookingError as e:
            raise HTTPException(409, str(e))
        return {
            "id": b["id"],
            "summary": bk.booking_summary(b),
            # Pixel shu event_id bilan yuboradi → Meta server hodisasi bilan birlashtiradi.
            "event_id": event_id_for(b["id"]),
            "value": b["price"],
            "service": b["service_name"],
        }

    return app

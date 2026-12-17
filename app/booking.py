"""Yozilish logikasi: Mini App ham, chatdagi qadam-baqadam yozilish ham shu yerdan o'tadi."""
import logging
import re
from datetime import date as Date, datetime, timedelta, timezone

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .config import Config
from .db import DB, SlotTakenError
from .meta import MetaCAPI
from .prompt import fmt_price

log = logging.getLogger(__name__)

TASHKENT = timezone(timedelta(hours=5))  # O'zbekistonda yozgi vaqt yo'q
OPEN_HOUR, CLOSE_HOUR = 8, 20             # 08:00–20:00
SLOT_MIN = 30
DAYS_AHEAD = 7
CLOSED_WEEKDAYS = {6}                     # yakshanba
MIN_LEAD = timedelta(minutes=30)          # kamida 30 daqiqa oldin yozilish
WEEKDAYS_UZ = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"]


class BookingError(Exception):
    """Foydalanuvchiga ko'rsatiladigan xato."""


def now_tashkent() -> datetime:
    return datetime.now(TASHKENT)


def normalize_phone(raw: str) -> str | None:
    """'+998 90 123-45-67', '998901234567', '901234567' → '+998901234567'."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 9:
        digits = "998" + digits
    if len(digits) == 12 and digits.startswith("998"):
        return "+" + digits
    return None


def clean_name(raw: str) -> str | None:
    name = " ".join((raw or "").split())
    return name if 2 <= len(name) <= 60 else None


def available_days() -> list[Date]:
    today = now_tashkent().date()
    days = [today + timedelta(days=i) for i in range(DAYS_AHEAD + 1)]
    return [d for d in days if d.weekday() not in CLOSED_WEEKDAYS][:DAYS_AHEAD]


def day_label(d: Date) -> str:
    return f"{WEEKDAYS_UZ[d.weekday()]}, {d:%d.%m}"


async def free_slots(db: DB, service_id: int, day: str) -> list[str]:
    try:
        d = Date.fromisoformat(day)
    except ValueError:
        return []
    if d not in available_days():
        return []
    taken = await db.booked_times(service_id, day)
    earliest = now_tashkent() + MIN_LEAD
    slots = []
    t = datetime(d.year, d.month, d.day, OPEN_HOUR, tzinfo=TASHKENT)
    end = t.replace(hour=CLOSE_HOUR)
    while t < end:
        hhmm = f"{t:%H:%M}"
        if t >= earliest and hhmm not in taken:
            slots.append(hhmm)
        t += timedelta(minutes=SLOT_MIN)
    return slots


async def create_booking(db: DB, bot: Bot, cfg: Config, capi: "MetaCAPI", *, tg_id: int, name: str,
                         phone: str, service_id: int, day: str, time: str, channel: str,
                         meta_ctx: dict | None = None) -> dict:
    name_ok, phone_ok = clean_name(name), normalize_phone(phone)
    if not name_ok:
        raise BookingError("Ismni to'g'ri kiriting (2–60 belgi).")
    if not phone_ok:
        raise BookingError("Telefon raqamini +998 XX XXX XX XX ko'rinishida kiriting.")
    if not await db.service(service_id):
        raise BookingError("Bunday xizmat yo'q.")
    if time not in await free_slots(db, service_id, day):
        raise BookingError("Bu vaqt band yoki o'tib ketgan. Boshqa vaqtni tanlang.")
    try:
        booking_id = await db.create_booking(tg_id, name_ok, phone_ok, service_id, day, time, channel)
    except SlotTakenError:
        raise BookingError("Bu vaqtni hozirgina boshqa bemor oldi. Boshqa vaqtni tanlang.")

    booking = await db.booking(booking_id)
    await db.log_event(tg_id, "booked", {"booking_id": booking_id, "channel": channel})
    capi.schedule(booking, meta_ctx)  # Meta Conversions API — fonda
    await notify_admin(db, bot, cfg, booking)
    await _safe_send(bot, tg_id,
                     f"✅ So'rovingiz qabul qilindi (#{booking_id}).\n{booking_summary(booking)}\n\n"
                     "Administrator tasdiqlagach, shu yerga xabar keladi.")
    return booking


def booking_summary(b: dict) -> str:
    d = Date.fromisoformat(b["date"])
    return (f"🩺 {b['service_name']} — {fmt_price(b['price'])}\n"
            f"🗓 {day_label(d)}, {b['time']}")


async def notify_admin(db: DB, bot: Bot, cfg: Config, b: dict) -> None:
    if not cfg.admin_chat_id:
        log.warning("ADMIN_CHAT_ID yo'q — yozilish #%s adminga yuborilmadi", b["id"])
        return
    source = await db.user_source(b["tg_id"]) or "organic"
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"adm:ok:{b['id']}"),
        InlineKeyboardButton(text="❌ Bekor qilish", callback_data=f"adm:no:{b['id']}"),
    ]])
    await _safe_send(
        bot, cfg.admin_chat_id,
        f"🆕 Yangi yozilish #{b['id']}\n{booking_summary(b)}\n"
        f"👤 {b['name']}\n📞 {b['phone']}\n"
        f"📈 Manba: {source} · kanal: {b['channel']}",
        reply_markup=kb,
    )


async def _safe_send(bot: Bot, chat_id: int, text: str, **kw) -> None:
    try:
        await bot.send_message(chat_id, text, **kw)
    except Exception as e:  # foydalanuvchi botni bloklagan bo'lishi mumkin
        log.warning("Xabar yuborilmadi (%s): %r", chat_id, e)

"""Mini App ochilmasa — chatning o'zida qadam-baqadam yozilish (FSM) va admin tugmalari."""
from datetime import date as Date

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
                           Message, ReplyKeyboardMarkup)

from . import booking as bk
from .config import Config
from .db import DB
from .prompt import fmt_price

router = Router()


class Book(StatesGroup):
    service = State()
    day = State()
    time = State()
    name = State()
    phone = State()
    confirm = State()


def _kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows
    ])


def _chunks(items: list, n: int) -> list[list]:
    return [items[i:i + n] for i in range(0, len(items), n)]


CANCEL_ROW = [("✖️ Bekor qilish", "fs:cancel")]
SHARE_PHONE = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="📱 Raqamni yuborish", request_contact=True)]],
    resize_keyboard=True, one_time_keyboard=True,
)


# ---------- Boshlash va bekor qilish ----------

@router.callback_query(F.data == "fs:start")
async def start_chat_booking(cb: CallbackQuery, state: FSMContext, db: DB) -> None:
    await state.clear()
    await state.set_state(Book.service)
    await db.log_event(cb.from_user.id, "form_open", {"channel": "chat"})
    rows = [[(f"{s['name_uz']} · {fmt_price(s['price'])}", f"fs:svc:{s['id']}")] for s in await db.services()]
    await cb.message.answer("1/5. Xizmatni tanlang:", reply_markup=_kb(rows + [CANCEL_ROW]))
    await cb.answer()


@router.callback_query(F.data == "fs:cancel")
async def cancel_cb(cb: CallbackQuery, state: FSMContext) -> None:
    from .bot import MENU
    await state.clear()
    await cb.message.answer("Yozilish bekor qilindi.", reply_markup=MENU)
    await cb.answer()


@router.message(Command("cancel"), StateFilter(Book))
async def cancel_cmd(message: Message, state: FSMContext) -> None:
    from .bot import MENU
    await state.clear()
    await message.answer("Yozilish bekor qilindi.", reply_markup=MENU)


# ---------- Qadamlar ----------

@router.callback_query(Book.service, F.data.startswith("fs:svc:"))
async def pick_service(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(service_id=int(cb.data.split(":")[2]))
    await state.set_state(Book.day)
    days = [(bk.day_label(d), f"fs:day:{d.isoformat()}") for d in bk.available_days()]
    await cb.message.edit_text("2/5. Kunni tanlang:", reply_markup=_kb(_chunks(days, 3) + [CANCEL_ROW]))
    await cb.answer()


@router.callback_query(Book.day, F.data.startswith("fs:day:"))
async def pick_day(cb: CallbackQuery, state: FSMContext, db: DB) -> None:
    day = cb.data.split(":", 2)[2]
    data = await state.get_data()
    times = await bk.free_slots(db, data["service_id"], day)
    if not times:
        await cb.answer("Bu kunda bo'sh vaqt yo'q, boshqa kunni tanlang.", show_alert=True)
        return
    await state.update_data(day=day)
    await state.set_state(Book.time)
    buttons = [(t, f"fs:t:{t}") for t in times]
    await cb.message.edit_text("3/5. Vaqtni tanlang:", reply_markup=_kb(_chunks(buttons, 4) + [CANCEL_ROW]))
    await cb.answer()


@router.callback_query(Book.time, F.data.startswith("fs:t:"))
async def pick_time(cb: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(time=cb.data.split(":", 2)[2])
    await state.set_state(Book.name)
    await cb.message.edit_text("4/5. Ismingizni yozing:")
    await cb.answer()


@router.message(Book.name, F.text)
async def got_name(message: Message, state: FSMContext) -> None:
    name = bk.clean_name(message.text)
    if not name:
        await message.answer("Ismni 2–60 belgi bilan yozing.")
        return
    await state.update_data(name=name)
    await state.set_state(Book.phone)
    await message.answer("5/5. Telefon raqamingizni yuboring (tugma orqali yoki +998 XX XXX XX XX):",
                         reply_markup=SHARE_PHONE)


@router.message(Book.phone, F.contact | F.text)
async def got_phone(message: Message, state: FSMContext, db: DB) -> None:
    if message.contact:
        if message.contact.user_id != message.from_user.id:
            await message.answer("Iltimos, o'zingizning raqamingizni yuboring.")
            return
        raw = message.contact.phone_number
    else:
        raw = message.text
    phone = bk.normalize_phone(raw)
    if not phone:
        await message.answer("Raqamni +998 XX XXX XX XX ko'rinishida yuboring.")
        return
    await state.update_data(phone=phone)
    await state.set_state(Book.confirm)
    data = await state.get_data()
    svc = await db.service(data["service_id"])
    summary = (f"🩺 {svc['name_uz']} — {fmt_price(svc['price'])}\n"
               f"🗓 {bk.day_label(Date.fromisoformat(data['day']))}, {data['time']}\n"
               f"👤 {data['name']}\n📞 {phone}")
    from .bot import MENU
    await message.answer("Raqam qabul qilindi.", reply_markup=MENU)
    await message.answer(f"Tekshiring:\n\n{summary}",
                         reply_markup=_kb([[("✅ Tasdiqlash", "fs:yes")], CANCEL_ROW]))


@router.callback_query(Book.confirm, F.data == "fs:yes")
async def confirm(cb: CallbackQuery, state: FSMContext, db: DB, bot: Bot, cfg: Config, capi) -> None:
    data = await state.get_data()
    try:
        await bk.create_booking(db, bot, cfg, capi, tg_id=cb.from_user.id, name=data["name"], phone=data["phone"],
                                service_id=data["service_id"], day=data["day"], time=data["time"],
                                channel="chat")
    except bk.BookingError as e:
        await cb.answer(str(e), show_alert=True)
        await state.set_state(Book.day)
        days = [(bk.day_label(d), f"fs:day:{d.isoformat()}") for d in bk.available_days()]
        await cb.message.edit_text("Kunni qaytadan tanlang:", reply_markup=_kb(_chunks(days, 3) + [CANCEL_ROW]))
        return
    await state.clear()
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer()


@router.message(StateFilter(Book))
async def in_flow_hint(message: Message) -> None:
    await message.answer("Tugmalardan birini tanlang yoki /cancel yozing.")


# ---------- Admin: tasdiqlash / bekor qilish ----------

@router.callback_query(F.data.regexp(r"^adm:(ok|no):\d+$"))
async def admin_decision(cb: CallbackQuery, db: DB, bot: Bot, cfg: Config) -> None:
    if cfg.admin_chat_id is None or cb.message.chat.id != cfg.admin_chat_id:
        await cb.answer("Bu tugma faqat admin uchun.", show_alert=True)
        return
    _, action, raw_id = cb.data.split(":")
    booking_id = int(raw_id)
    status = "confirmed" if action == "ok" else "cancelled"
    if not await db.set_booking_status(booking_id, status):
        await cb.answer("Bu yozilish allaqachon ko'rib chiqilgan.", show_alert=True)
        return

    b = await db.booking(booking_id)
    await db.log_event(b["tg_id"], "confirmed" if status == "confirmed" else "cancelled",
                       {"booking_id": booking_id, "by": cb.from_user.id})
    mark = "✅ Tasdiqlandi" if status == "confirmed" else "❌ Bekor qilindi"
    who = cb.from_user.full_name
    await cb.message.edit_text(f"{cb.message.text}\n\n{mark} — {who}", reply_markup=None)
    user_text = (f"✅ Qabulingiz tasdiqlandi (#{booking_id}).\n{bk.booking_summary(b)}\n\nSizni kutamiz!"
                 if status == "confirmed" else
                 f"❌ Afsuski, #{booking_id} yozilish bekor qilindi. Boshqa vaqtni tanlab, qayta yozilishingiz mumkin.")
    await bk._safe_send(bot, b["tg_id"], user_text)
    await cb.answer(mark)

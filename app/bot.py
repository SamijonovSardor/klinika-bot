import asyncio
import logging
import re
from collections import defaultdict, deque

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import (InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message,
                           ReplyKeyboardMarkup, WebAppInfo)

from .config import Config
from aiogram.utils.chat_action import ChatActionSender

from .db import DB
from .llm import LLMError
from .prompt import build_system_prompt, fmt_price

log = logging.getLogger(__name__)
router = Router()

BTN_SERVICES = "🩺 Xizmatlar va narxlar"
BTN_BOOK = "📅 Qabulga yozilish"
BTN_CONTACT = "📍 Manzil va ish vaqti"

MENU = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text=BTN_SERVICES)], [KeyboardButton(text=BTN_BOOK), KeyboardButton(text=BTN_CONTACT)]],
    resize_keyboard=True,
    input_field_placeholder="Savolingizni yozing…",
)

HISTORY_TURNS = 6      # oxirgi 3 savol-javob
MAX_QUESTION_LEN = 1000
_history: dict[int, deque] = defaultdict(lambda: deque(maxlen=HISTORY_TURNS))
_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

_SOURCE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def parse_source(arg: str | None) -> str:
    """t.me/bot?start=fb_kampaniya1 → 'fb_kampaniya1'; parametrsiz → 'organic'."""
    return arg if arg and _SOURCE_RE.match(arg) else "organic"


@router.message(CommandStart())
async def on_start(message: Message, command: CommandObject, state: FSMContext, db: DB, clinic: dict) -> None:
    await state.clear()
    user = message.from_user
    source = parse_source(command.args)
    await db.upsert_user(user.id, user.first_name, user.username, source)
    await db.log_event(user.id, "start", {"source": source})
    _history.pop(user.id, None)
    await message.answer(
        f"Assalomu alaykum, {user.first_name or ''}! 👋\n"
        f"Men {clinic['name']} yordamchisiman.\n\n"
        "Xizmatlar, narxlar, tahlillarga tayyorgarlik yoki ish vaqti haqida o'zbek yoki rus tilida "
        "so'rang — javob beraman. Qabulga yozilish uchun pastdagi tugmani bosing.",
        reply_markup=MENU,
    )


@router.message(Command("myid"))
async def on_myid(message: Message) -> None:
    # ADMIN_CHAT_ID ni topish uchun: shaxsiy chatda yoki admin guruhida /myid yozing.
    await message.answer(f"Chat ID: {message.chat.id}")


@router.message(F.text == BTN_SERVICES)
async def on_services(message: Message, db: DB) -> None:
    await db.log_event(message.from_user.id, "view_services")
    lines = [f"• {s['name_uz']} — {fmt_price(s['price'])} ({s['duration_min']} daq.)" for s in await db.services()]
    await message.answer("Xizmatlar va narxlar:\n\n" + "\n".join(lines), reply_markup=MENU)


@router.message(F.text == BTN_CONTACT)
async def on_contact(message: Message, clinic: dict) -> None:
    await message.answer(
        f"📍 {clinic['address']}\n🧭 {clinic['landmark']}\n🕘 {clinic['hours']}\n📞 {clinic['phone']}",
        reply_markup=MENU,
    )


@router.message(F.text == BTN_BOOK)
async def on_book(message: Message, state: FSMContext, db: DB, cfg: Config) -> None:
    await state.clear()
    await db.log_event(message.from_user.id, "booking_click")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📝 Formani ochish", web_app=WebAppInfo(url=cfg.webapp_url))],
        [InlineKeyboardButton(text="💬 Chatda yozilish", callback_data="fs:start")],
    ])
    await message.answer("Qabulga yozilish: formani oching yoki shu chatning o'zida yoziling.", reply_markup=kb)


@router.message(StateFilter(None), F.text)
async def on_question(message: Message, bot: Bot, db: DB, llm, clinic: dict) -> None:
    user_id = message.from_user.id
    question = message.text.strip()[:MAX_QUESTION_LEN]
    lock = _locks[user_id]
    if lock.locked():
        await message.answer("Oldingi savolingizga javob tayyorlanyapti, bir soniya…")
        return

    async with lock, ChatActionSender.typing(bot=bot, chat_id=message.chat.id):
        history = _history[user_id]
        system = build_system_prompt(clinic, await db.services())
        try:
            answer = await llm.chat(system, [*history, {"role": "user", "text": question}])
        except LLMError as e:
            log.warning("LLM xatosi (%s): %s", llm.name, e)
            await db.log_event(user_id, "llm_error", {"provider": llm.name})
            await message.answer(
                f"Kechirasiz, hozir javob bera olmadim. Iltimos, qayta urinib ko'ring yoki {clinic['phone']} "
                "raqamiga qo'ng'iroq qiling.",
                reply_markup=MENU,
            )
            return

        history.append({"role": "user", "text": question})
        history.append({"role": "assistant", "text": answer})
        # Savol matni bazaga yozilmaydi (shaxsiy ma'lumot bo'lishi mumkin) — faqat uzunligi.
        await db.log_event(user_id, "question", {"provider": llm.name, "len": len(question)})
        await message.answer(answer[:4000], reply_markup=MENU)


@router.message(StateFilter(None))
async def on_other(message: Message) -> None:
    await message.answer("Hozircha faqat matnli savollarga javob beraman.", reply_markup=MENU)

"""/stats — voronka: qaysi reklama manbasidan kelganlar qaysi qadamgacha yetdi."""
from html import escape

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from .config import Config
from .db import DB

router = Router()

STEPS = [
    ("start", "Botni ochdi"),
    ("question", "Savol berdi"),
    ("booking_click", "Yozilishni bosdi"),
    ("form_open", "Formani ochdi"),
    ("booked", "Yozildi"),
    ("confirmed", "Tasdiqlandi"),
]


def pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "—"


def format_funnel(funnel: dict[str, dict[str, int]], capi: dict[str, int], days: int | None) -> str:
    period = f"oxirgi {days} kun" if days else "butun davr"
    total = {step: sum(src.get(step, 0) for src in funnel.values()) for step, _ in STEPS}
    base = total["start"]

    lines = [f"📊 Voronka — {period}", "", "<pre>"]
    for step, label in STEPS:
        lines.append(f"{label:<17}{total[step]:>5}  {pct(total[step], base):>4}")
    lines.append("</pre>")

    if funnel:
        lines += ["Manbalar (botni ochdi → yozildi):", "<pre>"]
        ranked = sorted(funnel.items(), key=lambda kv: (-kv[1].get("booked", 0), -kv[1].get("start", 0)))
        for source, steps in ranked[:15]:
            s, b = steps.get("start", 0), steps.get("booked", 0)
            lines.append(f"{escape(source)[:18]:<18}{s:>4} → {b:<3} {pct(b, s):>4}")
        lines.append("</pre>")
    else:
        lines.append("Bu davrda hodisa yo'q.")

    if capi:
        lines.append("Meta CAPI: " + ", ".join(f"{k} {v}" for k, v in sorted(capi.items())))
    lines.append("\nFoiz — botni ochganlarga nisbatan. /stats 7 — oxirgi 7 kun.")
    return "\n".join(lines)


@router.message(Command("stats"))
async def on_stats(message: Message, command: CommandObject, db: DB, cfg: Config) -> None:
    if cfg.admin_chat_id is None or message.chat.id != cfg.admin_chat_id:
        return  # oddiy foydalanuvchilar uchun bu buyruq yo'q
    arg = (command.args or "").strip()
    days = int(arg) if arg.isdigit() and 0 < int(arg) <= 365 else None
    text = format_funnel(await db.funnel(days), await db.capi_counts(days), days)
    await message.answer(text, parse_mode="HTML")

"""Bitta jarayon: Telegram bot (polling) + Mini App API (FastAPI/uvicorn).
1 GB RAM'li serverda ikkita alohida konteynerdan tejamliroq va bitta Bot obyektini bo'lishadi."""
import asyncio
import logging

import httpx
import uvicorn
from aiogram import Bot, Dispatcher

from .bot import router as main_router
from .chat_booking import router as booking_router
from .config import Config
from .db import DB, load_clinic
from .llm import make_provider
from .meta import MetaCAPI
from .stats import router as stats_router
from .webapp import create_app


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # URL'da token ko'rinmasin

    cfg = Config.from_env()
    db = DB(cfg.db_path)
    await db.init()

    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
        llm = make_provider(cfg, client)
        capi = MetaCAPI(cfg, client, db)
        bot = Bot(cfg.bot_token)
        dp = Dispatcher(db=db, llm=llm, clinic=load_clinic(), cfg=cfg, capi=capi)
        # Tartib muhim: /start va menyu tugmalari yozilish jarayonining ichida ham ishlasin.
        dp.include_router(stats_router)
        dp.include_router(main_router)
        dp.include_router(booking_router)

        server = uvicorn.Server(uvicorn.Config(
            create_app(db, bot, cfg, capi), host="0.0.0.0", port=8000,
            log_level="warning", proxy_headers=True, forwarded_allow_ips="*",
        ))
        me = await bot.get_me()
        logging.info("Bot ishga tushdi: @%s, LLM: %s, Mini App: %s, Meta CAPI: %s%s", me.username, llm.name,
                     cfg.webapp_url, "yoqilgan" if capi.enabled else "o'chiq",
                     " (test rejimi)" if cfg.meta_test_event_code else "")
        async def serve_web() -> None:
            await server.serve()       # SIGTERM'ni uvicorn ushlaydi…
            await dp.stop_polling()    # …va botni ham to'xtatamiz

        try:
            await asyncio.gather(dp.start_polling(bot, handle_signals=False), serve_web())
        finally:
            await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

import asyncio
import logging

import httpx
from aiogram import Bot, Dispatcher

from .bot import router
from .config import Config
from .db import DB, load_clinic
from .llm import make_provider


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # URL'da token ko'rinmasin

    cfg = Config.from_env()
    db = DB(cfg.db_path)
    await db.init()

    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
        llm = make_provider(cfg, client)
        bot = Bot(cfg.bot_token)
        dp = Dispatcher(db=db, llm=llm, clinic=load_clinic(), cfg=cfg)
        dp.include_router(router)
        me = await bot.get_me()
        logging.info("Bot ishga tushdi: @%s, LLM: %s", me.username, llm.name)
        try:
            await dp.start_polling(bot)
        finally:
            await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

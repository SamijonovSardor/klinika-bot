"""Botni Telegram'siz sinash: docker compose run --rm bot python -m app.ask "EKG qancha turadi?" """
import asyncio
import sys
import time

import httpx

from .config import Config
from .db import DB, load_clinic
from .llm import make_provider
from .prompt import build_system_prompt


async def main(questions: list[str]) -> None:
    cfg = Config.from_env()
    db = DB(cfg.db_path)
    await db.init()
    system = build_system_prompt(load_clinic(), await db.services())
    async with httpx.AsyncClient(timeout=60) as client:
        llm = make_provider(cfg, client)
        for q in questions:
            t = time.perf_counter()
            answer = await llm.chat(system, [{"role": "user", "text": q}])
            print(f"\n[{llm.name}, {time.perf_counter() - t:.1f} s] {q}\n→ {answer}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or ["EKG qancha turadi?"]))

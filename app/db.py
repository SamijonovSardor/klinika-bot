import json
from pathlib import Path

import aiosqlite

SEED_DIR = Path(__file__).resolve().parent.parent / "seed"

SCHEMA = """
CREATE TABLE IF NOT EXISTS services (
    id           INTEGER PRIMARY KEY,
    name_uz      TEXT    NOT NULL,
    name_ru      TEXT    NOT NULL,
    price        INTEGER NOT NULL,          -- so'm
    duration_min INTEGER NOT NULL,
    description  TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS users (
    tg_id      INTEGER PRIMARY KEY,
    first_name TEXT,
    username   TEXT,
    source     TEXT,                        -- /start parametri (reklama manbasi)
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Voronka qadamlari: start, view_services, question, booking_click, ...
CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY,
    tg_id      INTEGER NOT NULL,
    step       TEXT    NOT NULL,
    meta       TEXT,
    created_at TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_events_step ON events(step, tg_id);
"""


class DB:
    def __init__(self, path: str):
        self.path = path

    async def init(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.path) as db:
            await db.executescript(SCHEMA)
            (count,) = await (await db.execute("SELECT COUNT(*) FROM services")).fetchone()
            if count == 0:
                services = json.loads((SEED_DIR / "services.json").read_text(encoding="utf-8"))
                await db.executemany(
                    "INSERT INTO services (name_uz, name_ru, price, duration_min, description) "
                    "VALUES (:name_uz, :name_ru, :price, :duration_min, :description)",
                    services,
                )
            await db.commit()

    async def services(self) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute("SELECT * FROM services ORDER BY id")).fetchall()
            return [dict(r) for r in rows]

    async def upsert_user(self, tg_id: int, first_name: str | None, username: str | None,
                          source: str | None) -> None:
        # Manba faqat birinchi kirishda yoziladi (first-touch attribution).
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO users (tg_id, first_name, username, source) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(tg_id) DO UPDATE SET first_name = excluded.first_name, "
                "username = excluded.username, source = COALESCE(users.source, excluded.source)",
                (tg_id, first_name, username, source),
            )
            await db.commit()

    async def log_event(self, tg_id: int, step: str, meta: dict | None = None) -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                "INSERT INTO events (tg_id, step, meta) VALUES (?, ?, ?)",
                (tg_id, step, json.dumps(meta, ensure_ascii=False) if meta else None),
            )
            await db.commit()


def load_clinic() -> dict:
    return json.loads((SEED_DIR / "clinic.json").read_text(encoding="utf-8"))

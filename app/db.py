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

CREATE TABLE IF NOT EXISTS bookings (
    id         INTEGER PRIMARY KEY,
    tg_id      INTEGER NOT NULL,
    name       TEXT    NOT NULL,
    phone      TEXT    NOT NULL,            -- E.164: +998901234567
    service_id INTEGER NOT NULL REFERENCES services(id),
    date       TEXT    NOT NULL,            -- YYYY-MM-DD (Toshkent vaqti)
    time       TEXT    NOT NULL,            -- HH:MM
    status     TEXT    NOT NULL DEFAULT 'new',   -- new | confirmed | cancelled
    channel    TEXT    NOT NULL,            -- miniapp | chat
    capi_status TEXT,                       -- sent | failed | skipped
    capi_detail TEXT,                       -- fbtrace_id yoki xato matni
    created_at TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- Bitta xizmatning bitta vaqtiga faqat bitta faol yozilish.
CREATE UNIQUE INDEX IF NOT EXISTS uq_booking_slot
    ON bookings(service_id, date, time) WHERE status != 'cancelled';
"""


class SlotTakenError(Exception):
    pass


class DB:
    def __init__(self, path: str):
        self.path = path

    async def init(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.path) as db:
            await db.executescript(SCHEMA)
            # 3-kunda yaratilgan bazaga yangi ustunlarni qo'shish (oddiy migratsiya).
            cols = {r[1] for r in await (await db.execute("PRAGMA table_info(bookings)")).fetchall()}
            for col in ("capi_status", "capi_detail"):
                if col not in cols:
                    await db.execute(f"ALTER TABLE bookings ADD COLUMN {col} TEXT")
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


    async def service(self, service_id: int) -> dict | None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute("SELECT * FROM services WHERE id = ?", (service_id,))).fetchone()
            return dict(row) if row else None

    async def booked_times(self, service_id: int, date: str) -> set[str]:
        async with aiosqlite.connect(self.path) as db:
            rows = await (await db.execute(
                "SELECT time FROM bookings WHERE service_id = ? AND date = ? AND status != 'cancelled'",
                (service_id, date),
            )).fetchall()
            return {r[0] for r in rows}

    async def user_source(self, tg_id: int) -> str | None:
        async with aiosqlite.connect(self.path) as db:
            row = await (await db.execute("SELECT source FROM users WHERE tg_id = ?", (tg_id,))).fetchone()
            return row[0] if row else None

    async def create_booking(self, tg_id: int, name: str, phone: str, service_id: int,
                             date: str, time: str, channel: str) -> int:
        async with aiosqlite.connect(self.path) as db:
            try:
                cur = await db.execute(
                    "INSERT INTO bookings (tg_id, name, phone, service_id, date, time, channel) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (tg_id, name, phone, service_id, date, time, channel),
                )
            except aiosqlite.IntegrityError:
                raise SlotTakenError
            await db.commit()
            return cur.lastrowid

    async def booking(self, booking_id: int) -> dict | None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute(
                "SELECT b.*, s.name_uz AS service_name, s.price FROM bookings b "
                "JOIN services s ON s.id = b.service_id WHERE b.id = ?",
                (booking_id,),
            )).fetchone()
            return dict(row) if row else None

    async def funnel(self, days: int | None) -> dict[str, dict[str, int]]:
        """{manba: {qadam: noyob foydalanuvchilar soni}}. Manba — foydalanuvchining birinchi /start parametri."""
        since = "AND e.created_at >= datetime('now', ?)" if days else ""
        params = (f"-{days} days",) if days else ()
        async with aiosqlite.connect(self.path) as db:
            rows = await (await db.execute(
                "SELECT COALESCE(u.source, 'organic'), e.step, COUNT(DISTINCT e.tg_id) "
                "FROM events e LEFT JOIN users u ON u.tg_id = e.tg_id "
                f"WHERE 1 = 1 {since} GROUP BY 1, 2",
                params,
            )).fetchall()
        result: dict[str, dict[str, int]] = {}
        for source, step, n in rows:
            result.setdefault(source, {})[step] = n
        return result

    async def capi_counts(self, days: int | None) -> dict[str, int]:
        since = "AND created_at >= datetime('now', ?)" if days else ""
        params = (f"-{days} days",) if days else ()
        async with aiosqlite.connect(self.path) as db:
            rows = await (await db.execute(
                f"SELECT COALESCE(capi_status, 'yo''q'), COUNT(*) FROM bookings WHERE 1 = 1 {since} GROUP BY 1",
                params,
            )).fetchall()
        return dict(rows)

    async def set_capi_status(self, booking_id: int, status: str, detail: str = "") -> None:
        async with aiosqlite.connect(self.path) as db:
            await db.execute("UPDATE bookings SET capi_status = ?, capi_detail = ? WHERE id = ?",
                             (status, detail[:500], booking_id))
            await db.commit()

    async def set_booking_status(self, booking_id: int, status: str) -> bool:
        """Faqat 'new' holatidagi yozilishni o'zgartiradi (ikki marta bosilmasin)."""
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute(
                "UPDATE bookings SET status = ? WHERE id = ? AND status = 'new'", (status, booking_id)
            )
            await db.commit()
            return cur.rowcount == 1


def load_clinic() -> dict:
    return json.loads((SEED_DIR / "clinic.json").read_text(encoding="utf-8"))

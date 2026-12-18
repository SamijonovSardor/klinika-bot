import asyncio
import importlib
import tempfile
import unittest
from pathlib import Path

from app.db import DB
from app.stats import format_funnel


class FunnelTest(unittest.TestCase):
    def test_counts_unique_users_by_first_source(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                db = DB(str(Path(tmp) / "t.db"))
                await db.init()
                # 1 va 2 — reklamadan, 3 — o'zi topgan
                await db.upsert_user(1, "A", None, "fb_uzi")
                await db.upsert_user(2, "B", None, "fb_uzi")
                await db.upsert_user(3, "C", None, "organic")
                await db.upsert_user(1, "A", None, "insta")  # manba birinchi kirishdagidek qoladi
                for uid in (1, 2, 3):
                    await db.log_event(uid, "start")
                await db.log_event(1, "question")
                await db.log_event(1, "question")  # bir odam ikki marta — bitta deb sanaladi
                await db.log_event(1, "booked")
                return await db.funnel(None), await db.funnel(7)

        all_time, week = asyncio.run(go())
        self.assertEqual(all_time["fb_uzi"], {"start": 2, "question": 1, "booked": 1})
        self.assertEqual(all_time["organic"], {"start": 1})
        self.assertNotIn("insta", all_time)
        self.assertEqual(week, all_time)

    def test_format(self):
        text = format_funnel({"fb_uzi": {"start": 4, "booked": 1}}, {"sent": 1}, 7)
        self.assertIn("oxirgi 7 kun", text)
        self.assertIn("25%", text)
        self.assertIn("Meta CAPI: sent 1", text)

    def test_format_empty(self):
        self.assertIn("hodisa yo'q", format_funnel({}, {}, None))


class ImportTest(unittest.TestCase):
    def test_main_imports(self):
        # 4-kundagi xato (import qolib ketgan) shu test bilan ushlanadi.
        importlib.import_module("app.main")


if __name__ == "__main__":
    unittest.main()

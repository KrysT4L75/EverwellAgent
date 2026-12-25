"""User-entered medication reminders. No model, task scheduler or prescription logic."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .database import Database
from .util import now, uid

_SCHEMA = """
CREATE TABLE IF NOT EXISTS care_medication (
 id TEXT PRIMARY KEY, label TEXT NOT NULL, clock TEXT NOT NULL,
 first_day TEXT NOT NULL, repeat TEXT NOT NULL, state TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS live_medication ON care_medication(
 label,clock,repeat,CASE WHEN repeat='daily' THEN '' ELSE first_day END
) WHERE state!='removed';
CREATE TABLE IF NOT EXISTS care_medication_day (
 reminder_id TEXT NOT NULL REFERENCES care_medication(id),
 day TEXT NOT NULL, result TEXT, marked_at TEXT, notified INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(reminder_id, day)
);
"""


def _date(raw: str) -> date:
    if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", raw):
        raise ValueError("请核对日期")
    return date.fromisoformat(raw)


class Medication:
    def __init__(self, db: Database, timezone):
        self.db = db
        self.timezone = timezone

    def local(self) -> datetime:
        return datetime.now(ZoneInfo(self.timezone()))

    async def initialize(self):
        async with self.db.connect() as db:
            await db.executescript(_SCHEMA)

    async def list(self, params: dict) -> dict:
        local = self.local()
        today = local.date().isoformat()
        items = await self.db.fetchall(
            """SELECT r.*, d.result, d.marked_at, COALESCE(d.notified, 0) AS notified
               FROM care_medication r LEFT JOIN care_medication_day d ON d.reminder_id=r.id AND d.day=?
               WHERE r.state!='removed' AND (r.repeat='daily' OR r.first_day>=?) ORDER BY clock,label""", (today, today),
        )
        history = await self.db.fetchall(
            """SELECT d.reminder_id,r.label,r.clock,d.day,d.result,d.marked_at FROM care_medication_day d
               JOIN care_medication r ON d.reminder_id=r.id WHERE d.result IS NOT NULL
               ORDER BY d.day DESC,d.marked_at DESC LIMIT 60"""
        )
        return {"today": today, "clock": local.strftime("%H:%M"), "timezone": self.timezone(),
                "items": [dict(r) for r in items], "history": [dict(r) for r in history]}

    async def status(self, params: dict) -> dict:
        """Read a single local day, including check-ins on subsequently removed reminders."""
        now_local = self.local()
        day = _date(params["day"]) if params.get("day") else now_local.date()
        rows = await self.db.fetchall(
            """SELECT r.label,r.clock,d.result,d.marked_at FROM care_medication r
               LEFT JOIN care_medication_day d ON r.id=d.reminder_id AND d.day=?
               WHERE d.result IS NOT NULL OR (r.state='active' AND r.first_day<=? AND
                     (r.repeat='daily' OR r.first_day=?)) ORDER BY r.clock,r.label""",
            (day.isoformat(),) * 3,
        )
        entries = []
        for row in rows:
            marked = row["marked_at"]
            entries.append({
                "label": row["label"], "clock": row["clock"],
                "status": {"taken": "已登记为已服", "skipped": "已登记为跳过", None: "未登记"}[row["result"]],
                "marked_at": datetime.fromisoformat(marked).astimezone(now_local.tzinfo).isoformat(timespec="minutes") if marked else None,
            })
        return {"day": day.isoformat(), "timezone": self.timezone(), "entries": entries,
                "scope": "已有打卡和当前启用的提醒。不能推断是否实际服用，也不能推断历史暂停时段。"}

    async def add(self, params: dict) -> dict:
        label, clock = params.get("label"), params.get("clock")
        first = _date(params.get("first_day"))
        repeat = params.get("repeat")
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 60 or "\n" in label:
            raise ValueError("请填写简短的用药名称")
        if not isinstance(clock, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
            raise ValueError("请核对提醒时间")
        if repeat not in ("daily", "once") or first < self.local().date():
            raise ValueError("请选择今天或之后的日期和提醒频次")
        async with self.db.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            rows = await db.execute_fetchall(
                """SELECT id FROM care_medication WHERE label=? AND clock=? AND state!='removed'
                   AND (repeat='daily' OR ?='daily' OR first_day=?) AND (repeat='daily' OR first_day>=?)""",
                (label.strip(), clock, repeat, first.isoformat(), self.local().date().isoformat()),
            )
            if rows:
                raise ValueError("已有同名、同一时间的提醒。请核对现有安排，包括暂停的提醒。")
            item = uid()
            await db.execute("INSERT INTO care_medication VALUES (?,?,?,?,?,'active')",
                             (item, label.strip(), clock, first.isoformat(), repeat))
            await db.commit()
        return {"id": item}

    async def change(self, params: dict) -> dict:
        """One transaction for stale tabs, duplicate alerts and daily check-ins."""
        rid, action = params.get("id"), params.get("action")
        if not isinstance(rid, str) or action not in ("pause", "resume", "remove", "taken", "skipped", "undo", "notify"):
            raise ValueError("请核对用药提醒和操作")
        async with self.db.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            matches = await db.execute_fetchall("SELECT * FROM care_medication WHERE id=? AND state!='removed'", (rid,))
            if not matches:
                raise ValueError("提醒已移除，请刷新后重试")
            row = matches[0]
            if action in ("pause", "resume", "remove"):
                state = {"pause": "paused", "resume": "active", "remove": "removed"}[action]
                await db.execute("UPDATE care_medication SET state=? WHERE id=?", (state, rid))
            else:
                local = self.local()
                day = _date(params.get("day"))
                if (day != local.date() or day < _date(row["first_day"]) or
                        (row["repeat"] == "once" and day.isoformat() != row["first_day"])):
                    raise ValueError("日期已变化，请刷新当天的用药提醒")
                if row["state"] != "active":
                    raise ValueError("该提醒已暂停")
                key = (rid, day.isoformat())
                await db.execute("INSERT OR IGNORE INTO care_medication_day(reminder_id,day) VALUES(?,?)", key)
                if action == "notify":
                    due = datetime.fromisoformat(f"{day}T{row['clock']}")
                    if not timedelta() <= local.replace(tzinfo=None) - due < timedelta(minutes=5):
                        return {"claimed": False}
                    cursor = await db.execute(
                        """UPDATE care_medication_day SET notified=1 WHERE reminder_id=? AND day=?
                           AND notified=0 AND result IS NULL""", key,
                    )
                    await db.commit()
                    return {"claimed": cursor.rowcount == 1}
                expected = params.get("previous")
                if expected not in (None, "taken", "skipped") or (action == "undo" and expected is None):
                    raise ValueError("请核对要更正的记录")
                result = None if action == "undo" else action
                cursor = await db.execute(
                    """UPDATE care_medication_day SET result=?,marked_at=? WHERE reminder_id=? AND day=? AND result IS ?""",
                    (result, now() if result else None, *key, expected),
                )
                if cursor.rowcount != 1:
                    raise ValueError("另一窗口已更新这条记录，请刷新后再操作")
            await db.commit()
        return {"ok": True}

"""Medication check-ins and alert deduplication in ephemeral local databases."""
from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import dotenv
import pytest

with patch.object(dotenv, "load_dotenv", return_value=False):
    from kore_next.database import Database
    from kore_next.medication import Medication


@pytest.fixture
async def service(tmp_path):
    meds = Medication(Database(tmp_path / "care.db"), lambda: "Asia/Shanghai")
    await meds.initialize()
    meds.local = lambda: datetime(2026, 12, 24, 8, 1, tzinfo=ZoneInfo(meds.timezone()))
    return meds


def entry(**extras):
    return {"label": "示例用药", "clock": "08:00", "first_day": "2026-12-24", "repeat": "daily", **extras}


async def test_no_automatic_confirmation_and_one_notification_per_day(service):
    rid = (await service.add(entry()))["id"]
    args = {"id": rid, "day": "2026-12-24", "action": "notify"}
    claims = await asyncio.gather(*[service.change(args) for _ in range(4)])
    assert sum(item["claimed"] for item in claims) == 1
    assert not (await service.list({}))["history"]
    await service.change({**args, "action": "taken"})
    with pytest.raises(ValueError, match="另一窗口"):
        await service.change({**args, "action": "skipped"})
    await service.change({**args, "action": "undo", "previous": "taken"})
    assert not (await service.list({}))["history"]
    await service.change({**args, "action": "skipped"})
    again = Medication(service.db, service.timezone)
    await again.initialize()
    again.local = lambda: service.local().replace(day=25)
    data = await again.list({})
    assert data["items"][0]["result"] is None and data["history"][0]["result"] == "skipped"
    with pytest.raises(ValueError, match="日期"):
        await again.change(args)
    assert (await again.change({**args, "day": "2026-12-25"}))["claimed"]


async def test_once_pause_removal_and_history(service):
    rid = (await service.add(entry(repeat="once")))["id"]
    args = {"id": rid, "day": "2026-12-24"}
    await service.change({**args, "action": "pause"})
    with pytest.raises(ValueError):
        await service.change({**args, "action": "taken"})
    await service.change({**args, "action": "resume"})
    await service.change({**args, "action": "taken"})
    assert not (await service.change({**args, "action": "notify"}))["claimed"]
    earlier = service.local()
    service.local = lambda: earlier.replace(day=25)
    assert not (await service.list({}))["items"]
    await service.change({**args, "action": "remove"})
    assert (await service.list({}))["history"][0]["result"] == "taken"
    with pytest.raises(ValueError):
        await service.change({**args, "action": "resume"})


async def test_no_alert_outside_window_or_checkin_for_future_day(service):
    for time in ("06:00", "08:02"):
        rid = (await service.add(entry(clock=time)))["id"]
        assert not (await service.change({"id": rid, "day": "2026-12-24", "action": "notify"}))["claimed"]
    rid = (await service.add(entry(first_day="2026-12-25")))["id"]
    with pytest.raises(ValueError):
        await service.change({"id": rid, "day": "2026-12-24", "action": "taken"})


@pytest.mark.parametrize("params", [
    {"clock": "24:00"}, {"clock": "16:70"}, {"repeat": "hourly"}, {"label": "  "},
    {"first_day": "2026-11-31"}, {"first_day": "2026-12-23"}, {"label": None},
])
async def test_invalid_and_duplicate_reminders(service, params):
    with pytest.raises(ValueError):
        await service.add(entry(**params))
    await service.add(entry())
    with pytest.raises(ValueError, match="已有"):
        await service.add(entry(repeat="once"))

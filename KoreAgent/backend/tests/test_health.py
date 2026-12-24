from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from kore_next.database import Database
from kore_next.health import HEALTH_SCHEMAS, HealthService

BP = {"metric": "blood_pressure", "unit": "mmHg", "systolic": 126, "diastolic": 82, "measured_at": "2025-01-01T07:15"}
WEIGHT = {"metric": "weight", "unit": "kg", "value": 60, "measured_at": "2025-01-01"}
GLUCOSE = {"metric": "glucose", "unit": "mmol/L", "value": 5.6, "measured_at": "2025-01-01"}
WEEK = {"end_date": "2025-01-07"}


@pytest.fixture
async def health(tmp_path: Path) -> HealthService:
    db = Database(tmp_path / "health-test.db")
    await db.initialize()
    service = HealthService(db)
    await service.initialize()
    return service


async def test_empty_default_window_and_schema(health: HealthService):
    await health.initialize()
    result = await health.summary({})
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    assert result["today"] == result["end_date"] == today.isoformat()
    assert result["weekday"] == "周" + "一二三四五六日"[today.weekday()]
    assert result["start_date"] == (today - timedelta(days=6)).isoformat()
    assert result["days"] == len(result["missing_days"]) == 7
    assert result["records"] == result["groups"] == []
    assert result["record_count"] == 0
    assert set(HEALTH_SCHEMAS) == {"health_log", "health_summary", "health_correct"}
    for schema in HEALTH_SCHEMAS.values():
        assert schema["additionalProperties"] is False
        assert "source_ref" not in schema["properties"]
        assert schema == json.loads(json.dumps(schema))


async def test_pressure_pair_with_optional_pulse_and_context_filter(health: HealthService):
    result = await health.log({**BP, "heart_rate": 72, "note": " 早起 "}, source_ref="user-message-7")
    record = result["record"]
    assert not result["duplicate"]
    assert record["measured_at"] == "2025-01-01T07:15:00+08:00"
    assert record["created_at"] != record["measured_at"]
    assert (record["source"], record["source_ref"], record["note"]) == ("user", "user-message-7", "早起")
    assert "value" not in record
    await health.log({**BP, "measured_at": "2025-01-01T11:00", "context": "clinic"}, source_ref="clinic")
    pulse = {"metric": "heart_rate", "value": 76, "unit": "bpm"}
    await health.log({**pulse, "measured_at": "2025-01-01T19:15"}, source_ref="evening")
    result = await health.summary({**WEEK, "context": "home"})
    assert result["record_count"] == 2
    assert [g["metric"] for g in result["groups"]] == ["systolic", "diastolic", "heart_rate"]
    assert {g["metric"]: (g["mean"], g["unit"]) for g in result["groups"]} == {
        "systolic": (126, "mmHg"),
        "diastolic": (82, "mmHg"),
        "heart_rate": (74, "bpm"),
    }
    assert result["records"][1] == record
    assert all(g["change"] is None and g["change_vs_previous"] is None for g in result["groups"])
    pulse_only = await health.summary({**WEEK, "metric": "heart_rate"})
    assert [g["metric"] for g in pulse_only["groups"]] == ["heart_rate"]
    assert pulse_only["groups"][0]["count"] == pulse_only["record_count"] == 2
    with pytest.raises(ValueError, match="冲突"):
        await health.log({**pulse, "measured_at": BP["measured_at"]}, source_ref="same-pulse")


async def test_daily_equal_weight_and_previous_window(health: HealthService):
    for stamp, value in [
        ("2024-12-28", 80),
        ("2024-12-29", 51),
        ("2024-12-31", 55),
        ("2025-01-01T09:00", 60),
        ("2025-01-01T15:00", 64),
        ("2025-01-03", 66),
        ("2025-01-04", 88),
    ]:
        await health.log({**WEIGHT, "measured_at": stamp, "value": value}, source_ref="batch")
    result = await health.summary({"start_date": "2025-01-01", "end_date": "2025-01-03", "limit": 1})
    assert result["record_count"] == 3 and len(result["records"]) == 1
    assert result["records"][0]["value"] == 66
    assert result["previous_start_date"] == "2024-12-29" and result["previous_end_date"] == "2024-12-31"
    (group,) = result["groups"]
    assert group["daily"] == [
        {"date": "2025-01-01", "weekday": "周三", "count": 2, "mean": 62},
        {"date": "2025-01-02", "weekday": "周四", "count": 0, "mean": None},
        {"date": "2025-01-03", "weekday": "周五", "count": 1, "mean": 66},
    ]
    assert group["missing_days"] == result["missing_days"] == ["2025-01-02"]
    assert group["days_recorded"] == group["previous_days_recorded"] == 2
    assert group["previous_count"] == 2 and (group["first_date"], group["last_date"]) == ("2025-01-01", "2025-01-03")
    assert group["mean"] == 64 and group["previous_mean"] == 53
    assert group["change_vs_previous"] == 11
    assert (group["first"], group["last"], group["change"]) == (62, 66, 4)


async def test_units_and_glucose_contexts_are_never_pooled(health: HealthService):
    for metric, unit in (("ldl", "mmol/L"), ("hdl", "mg/dL"), ("tc", "mmol/L"), ("tg", "mg/dL"), ("hba1c", "%"), ("weight", "lb")):
        await health.log({**WEIGHT, "metric": metric, "unit": unit}, source_ref="check-up")
    for context in ("fasting", "postprandial", "random"):
        await health.log({**GLUCOSE, "context": context}, source_ref="glucose")
    await health.log({**GLUCOSE, "unit": "mg/dL", "context": "fasting", "value": 96, "measured_at": "2025-01-02"}, source_ref="meter-b")
    await health.log({**GLUCOSE, "context": "postprandial", "measured_at": "2024-12-31"}, source_ref="previous")
    result = await health.summary({**WEEK, "limit": 0})
    assert len(result["groups"]) == result["record_count"] == 10
    assert result["records"] == []
    glucose = await health.summary({**WEEK, "metric": "glucose"})
    assert {(g["unit"], g["context"], g["previous_mean"]) for g in glucose["groups"]} == {
        ("mmol/L", "fasting", None),
        ("mmol/L", "postprandial", 5.6),
        ("mmol/L", "random", None),
        ("mg/dL", "fasting", None),
    }
    fasting = await health.summary({**WEEK, "context": "fasting", "unit": "mg/dL"})
    assert fasting["record_count"] == 1 and fasting["groups"][0]["mean"] == 96


async def test_timezone_midnight_date_only_and_dst(health: HealthService):
    await health.log({**WEIGHT, "measured_at": "2024-12-31T16:00Z"}, source_ref="utc")
    await health.log({**WEIGHT, "measured_at": "2024-12-31T15:59:59Z", "value": 63}, source_ref="utc")
    await health.log({**GLUCOSE, "context": "random"}, source_ref="date-only")
    local = await health.summary({"days": 1, "end_date": "2025-01-01"})
    assert local["record_count"] == 2
    assert local["records"][0]["measured_at"] == "2025-01-01T00:00:00+08:00"
    utc = await health.summary({"days": 1, "end_date": "2025-01-01", "timezone": "UTC"})
    assert utc["record_count"] == 1 and utc["records"][0]["measured_at"] == "2025-01-01"
    for stamp in ("2024-03-10T02:30", "2024-11-03T01:30"):
        with pytest.raises(ValueError, match="夏令时"):
            await health.log({**WEIGHT, "measured_at": stamp, "timezone": "America/New_York"}, source_ref="ny")
    for suffix in ("-04:00", "-05:00"):
        await health.log({**WEIGHT, "measured_at": "2024-11-03T01:30" + suffix, "timezone": "America/New_York"}, source_ref="ny")
    ny = await health.summary({"days": 1, "end_date": "2024-11-03", "timezone": "America/New_York"})
    assert ny["record_count"] == 2
    assert [r["measured_at"][-6:] for r in ny["records"]] == ["-05:00", "-04:00"]


async def test_correction_void_history_and_retries_survive_restart(health: HealthService):
    entry = {**BP, "heart_rate": 70, "request_id": "entry"}
    first = (await health.log(entry, source_ref="first-message"))["record"]
    patch = {"record_id": first["id"], "systolic": 124, "heart_rate": None}
    second = (await health.correct(patch, source_ref="correction"))["record"]
    assert second["supersedes"] == first["id"] and second["id"] != first["id"]
    assert second["diastolic"] == 82 and second["systolic"] == 124 and "heart_rate" not in second
    assert (await health.correct(patch, source_ref="correction")) == {"duplicate": True, "record": second}
    with pytest.raises(ValueError, match="已被更正"):
        await health.correct({**patch, "systolic": 125}, source_ref="stale")
    alias = {**BP, "systolic": 124, "request_id": "duplicate-log"}
    for _ in range(2):
        assert (await health.log(alias, source_ref="alias")) == {"duplicate": True, "record": second}
    third = (await health.correct({"record_id": second["id"], "measured_at": "2025-02-03"}, source_ref="move"))["record"]
    assert (await health.summary(WEEK))["record_count"] == 0
    assert (await health.summary({"end_date": "2025-02-03"}))["records"] == [third]
    deleted = await health.void({"record_id": third["id"]}, source_ref="manual")
    assert deleted["record"]["voided"] and deleted["record"]["supersedes"] == third["id"]
    restarted = HealthService(Database(health.db.path))
    await restarted.initialize()
    assert (await restarted.void({"record_id": third["id"]}, source_ref="manual"))["duplicate"]
    assert (await restarted.log(entry, source_ref="retry")) == {"duplicate": True, "record": first}
    assert (await restarted.summary({"start_date": "2025-01-01", "end_date": "2025-02-03"}))["record_count"] == 0
    history = await restarted.db.fetchall("SELECT * FROM health_records ORDER BY rowid")
    assert [r["source_ref"] for r in history] == ["first-message", "correction", "move", "manual"]
    assert history[0]["systolic"] == 126 and history[0]["heart_rate"] == 70


async def test_concurrent_idempotency_and_single_correction_winner(health: HealthService):
    results = await asyncio.gather(*(health.log({**WEIGHT, "request_id": "same"}, source_ref=f"u{i}") for i in range(8)))
    assert sum(not r["duplicate"] for r in results) == 1
    assert len({r["record"]["id"] for r in results}) == 1
    with pytest.raises(ValueError, match="request_id"):
        await health.log({**WEIGHT, "value": 65, "request_id": "same"}, source_ref="u1")
    with pytest.raises(ValueError, match="冲突"):
        await health.log({**WEIGHT, "value": 65}, source_ref="new-message")
    target = results[0]["record"]["id"]
    edits = await asyncio.gather(
        *(health.correct({"record_id": target, "value": value}, source_ref="edit") for value in (63, 64)),
        return_exceptions=True,
    )
    assert sum(isinstance(r, ValueError) for r in edits) == 1
    result = await health.summary(WEEK)
    assert result["record_count"] == 1 and result["records"][0]["value"] in (63, 64)


async def test_overlapping_measurements_do_not_silently_merge(health: HealthService):
    second = {**WEIGHT, "measured_at": "2025-01-02"}
    original = (await health.log(WEIGHT, source_ref="first-day"))["record"]
    await health.log(second, source_ref="second-day")
    with pytest.raises(ValueError, match="冲突"):
        await health.correct({"record_id": original["id"], "measured_at": second["measured_at"]}, source_ref="move")
    # A failed edit must not retire the original or invalidate a later, unrelated correction.
    await health.correct({"record_id": original["id"], "value": 65}, source_ref="correction")
    assert [r["value"] for r in (await health.summary(WEEK))["records"]] == [60, 65]
    first = await health.log(BP, source_ref="local-time")
    same = await health.log({**BP, "measured_at": "2024-12-31T23:15:00Z"}, source_ref="utc")
    assert same == {"record": first["record"], "duplicate": True}
    with pytest.raises(ValueError, match="冲突"):
        await health.log({**BP, "measured_at": "2024-12-31T23:15:00Z", "diastolic": 87}, source_ref="utc")


async def test_measurement_changed_in_place_does_not_reuse_active_reading(health: HealthService):
    first = await health.log({**GLUCOSE, "context": "fasting"}, source_ref="u1")
    correction = {"record_id": first["record"]["id"], "context": "postprandial", "value": 92, "unit": "mg/dL"}
    await health.correct(correction, source_ref="u2")
    assert not (await health.summary({**WEEK, "context": "fasting"}))["groups"]
    (group,) = (await health.summary(WEEK))["groups"]
    assert (group["unit"], group["context"], group["mean"]) == ("mg/dL", "postprandial", 92)


@pytest.mark.parametrize(
    "change",
    [
        {"value": None},
        {"value": 0},
        {"value": True},
        {"value": -1},
        {"value": float("inf")},
        {"value": float("nan")},
        {"unit": "bpm"},
        {"metric": "unknown"},
        {"measured_at": "2025-02-30"},
        {"measured_at": "2025/01/01"},
        {"measured_at": (date.today() + timedelta(days=2)).isoformat()},
        {"timezone": "No/Such_Zone"},
        {"measured_at": None},
        {"source_ref": "untrusted"},
        {"context": "fasting"},
        {"note": "x" * 501},
        {"request_id": " "},
        {"heart_rate": 72},
        {"value": "61"},
        {"systolic": 124},
    ],
)
async def test_reject_invalid_log(health: HealthService, change: dict):
    with pytest.raises(ValueError):
        await health.log({**WEIGHT, **change}, source_ref="user")
    assert (await health.summary(WEEK))["record_count"] == 0


async def test_require_complete_measurements_and_explicit_changes(health: HealthService):
    for item in (GLUCOSE, {**BP, "value": 12}, {**BP, "systolic": 80}, {k: v for k, v in BP.items() if k != "diastolic"}):
        with pytest.raises(ValueError):
            await health.log(item, source_ref="user")
    saved = (await health.log(BP, source_ref="user"))["record"]
    for patch in ({}, {"timezone": "UTC"}, {"metric": "weight"}, {"systolic": 70}, {"record_id": "unknown", "systolic": 130}):
        with pytest.raises(ValueError):
            await health.correct({"record_id": saved["id"], **patch}, source_ref="correction")
    assert (await health.summary(WEEK))["records"] == [saved]


@pytest.mark.parametrize(
    "params",
    [
        {"days": 0},
        {"days": 367},
        {"days": True},
        {"days": 3, "start_date": "2025-01-01"},
        {"start_date": "2026-01-02", "end_date": "2026-01-01"},
        {"start_date": "yesterday"},
        {"end_date": "2025-02-29"},
        {"limit": 501},
        {"timezone": "bad"},
        {"end_date": "0001-01-01"},
        {"metric": "hba1c", "unit": "bpm"},
        {"metric": "weight", "context": "random"},
    ],
)
async def test_invalid_summary(health: HealthService, params: dict):
    with pytest.raises(ValueError):
        await health.summary(params)

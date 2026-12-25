"""本机单用户测量记录。更正和撤销均在原有 SQLite 库追加版本，保留历史。"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from statistics import mean
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiosqlite

from .database import Database
from .util import now, uid

_DEFAULT_ZONE = "Asia/Shanghai"
_UNITS = {
    "blood_pressure": ["mmHg"],
    "heart_rate": ["bpm"],
    "glucose": ["mmol/L", "mg/dL"],
    "hba1c": ["%", "mmol/mol"],
    "ldl": ["mmol/L", "mg/dL"],
    "hdl": ["mmol/L", "mg/dL"],
    "tg": ["mmol/L", "mg/dL"],
    "tc": ["mmol/L", "mg/dL"],
    "weight": ["kg", "lb"],
}
_CONTEXTS = {
    "glucose": ["fasting", "postprandial", "random"],
    "blood_pressure": ["home", "clinic", "unspecified"],
    "heart_rate": ["home", "clinic", "unspecified"],
}
_COMPONENT_ORDER = ("systolic", "diastolic", *(metric for metric in _UNITS if metric != "blood_pressure"))
_FILTERS = {
    "metric": {"type": "string", "enum": list(_UNITS)},
    "unit": {
        "type": "string",
        "enum": sorted({u for units in _UNITS.values() for u in units}),
        "description": "血压 mmHg，心率 bpm，血糖及血脂 mmol/L 或 mg/dL，糖化 % 或 mmol/mol，体重 kg 或 lb。按原单位记录和统计。",
    },
    "context": {"type": "string", "enum": sorted({c for contexts in _CONTEXTS.values() for c in contexts})},
    "timezone": {"type": "string", "description": "IANA 时区，默认 Asia/Shanghai。"},
}
_FIELDS = {
    **_FILTERS,
    "context": {
        **_FILTERS["context"],
        "description": "血糖须注明 fasting 空腹、postprandial 餐后或 random 随机。血压和心率默认 home，其余默认 unspecified。",
    },
    "measured_at": {
        "type": "string",
        "description": "实际测量时间，ISO 本地日期时间或带偏移时间。仅知道日期时填 YYYY-MM-DD，不推测时刻。",
    },
    "value": {"type": "number", "exclusiveMinimum": 0, "description": "除血压以外的单项数值。"},
    "systolic": {"type": "number", "exclusiveMinimum": 0, "description": "血压必填收缩压，单位 mmHg。"},
    "diastolic": {"type": "number", "exclusiveMinimum": 0, "description": "血压必填舒张压，单位 mmHg。"},
    "heart_rate": {"type": "number", "exclusiveMinimum": 0, "description": "仅用于血压同次附带的心率，单位 bpm。"},
    "note": {"type": "string", "maxLength": 500},
}
_REQUEST = {"request_id": {"type": "string", "minLength": 1, "maxLength": 128, "description": "重试同一次提交时复用的唯一标识。"}}
_TARGET = {"record_id": {"type": "string", "minLength": 1, "maxLength": 128}}


def _schema(properties: dict, *required: str) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


HEALTH_SCHEMAS: dict[str, dict] = {
    "health_log": _schema({**_FIELDS, **_REQUEST}, "metric", "unit", "measured_at"),
    "health_correct": _schema(
        {
            **_FIELDS,
            **_REQUEST,
            **_TARGET,
            "heart_rate": {"type": ["number", "null"], "exclusiveMinimum": 0, "description": "血压附带心率，null 清空。"},
        },
        "record_id",
    ),
    "health_summary": _schema(
        {
            **_FILTERS,
            "days": {"type": "integer", "minimum": 1, "maximum": 366, "description": "截至 end_date 的天数，默认 7。与 start_date 互斥。"},
            "start_date": {"type": "string", "format": "date", "description": "起始当地日期，含当天。"},
            "end_date": {"type": "string", "format": "date", "description": "结束当地日期，含当天。默认今天。"},
            "limit": {"type": "integer", "minimum": 0, "maximum": 500, "description": "返回原始记录条数，默认 30。0 仅返回统计。"},
        }
    ),
}
_VOID = _schema({**_TARGET, **_REQUEST}, "record_id")

_DDL = """
CREATE TABLE IF NOT EXISTS health_records(
    id TEXT PRIMARY KEY, metric TEXT NOT NULL, unit TEXT NOT NULL, context TEXT NOT NULL,
    measured_at TEXT NOT NULL, timezone TEXT NOT NULL, time_key TEXT NOT NULL,
    value REAL, systolic REAL, diastolic REAL, heart_rate REAL, note TEXT NOT NULL,
    created_at TEXT NOT NULL, source_ref TEXT NOT NULL,
    supersedes TEXT UNIQUE REFERENCES health_records(id), voided INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_health_time ON health_records(time_key);
CREATE TABLE IF NOT EXISTS health_requests(
    request_key TEXT PRIMARY KEY, payload_hash TEXT NOT NULL, record_id TEXT NOT NULL REFERENCES health_records(id)
);
"""
# A revision (including a void) retires its predecessor even when it moves outside the queried window.
_ACTIVE = """
SELECT * FROM health_records r WHERE r.voided=0
AND NOT EXISTS (SELECT 1 FROM health_records next WHERE next.supersedes=r.id)
"""


def _validate(params: dict, schema: dict) -> None:
    if not isinstance(params, dict):
        raise ValueError("参数必须是对象")
    fields = schema["properties"]
    if params.keys() - fields.keys():
        raise ValueError("不支持的字段 " + ", ".join(map(str, params.keys() - fields.keys())))
    for key in schema["required"]:
        if key not in params:
            raise ValueError(f"请提供 {key}")
    for key, value in params.items():
        field = fields[key]
        if field["type"] == "string":
            if not isinstance(value, str) or len(value.strip()) < field.get("minLength", 0) or len(value) > field.get("maxLength", 128):
                raise ValueError(f"请核对 {key} 的文本或长度")
            if "enum" in field and value not in field["enum"]:
                raise ValueError(f"{key} 必须为 " + " / ".join(field["enum"]))
        elif field["type"] == "integer":
            if type(value) is not int or not field["minimum"] <= value <= field["maximum"]:
                raise ValueError(f"{key} 必须是 {field['minimum']} 到 {field['maximum']} 的整数")
        elif value is None and "null" in field["type"]:
            continue
        elif type(value) not in (int, float) or not 0 < value <= sys.float_info.max:
            raise ValueError(f"{key} 必须是有限正数，缺失值请勿填 0")


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("timezone 必须为有效的 IANA 时区") from exc


def _day(value: str) -> date:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("请使用 YYYY-MM-DD 日期")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("请核对日期") from exc


def _time(value: str, zone: ZoneInfo) -> tuple[str, str]:
    # Keep a date without a time as a calendar date. Travel must not move it to a different day.
    if len(value) == 10:
        if _day(value) > datetime.now(zone).date():
            raise ValueError("测量日期不能在未来")
        return value, value
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:[0-5]\d)?", value):
        raise ValueError("measured_at 请使用 ISO 日期或日期时间")
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=zone)
            if dt.utcoffset() != dt.replace(fold=1).utcoffset():
                raise ValueError("ambiguous or nonexistent time")
        instant = dt.astimezone(UTC)
        local = instant.astimezone(zone)
    except (OverflowError, ValueError) as exc:
        raise ValueError("请核对测量时间，夏令时重复时刻须注明 UTC 偏移") from exc
    if instant > datetime.now(UTC):
        raise ValueError("测量时间不能在未来")
    return local.isoformat(), instant.isoformat(timespec="microseconds")


def _measurement(fields: dict) -> dict:
    metric = fields["metric"]
    if fields["unit"] not in _UNITS[metric]:
        raise ValueError(f"{metric} 的单位必须为 " + " / ".join(_UNITS[metric]))
    if metric == "glucose" and "context" not in fields:
        raise ValueError("血糖需说明 context（空腹、餐后或随机），请先确认")
    contexts = _CONTEXTS.get(metric, ["unspecified"])
    fields.setdefault("context", contexts[0])
    if fields["context"] not in contexts:
        raise ValueError(f"{metric} 的 context 必须为 " + " / ".join(contexts))
    if metric == "blood_pressure":
        if "value" in fields or not {"systolic", "diastolic"} <= fields.keys():
            raise ValueError("血压须同时提供 systolic 和 diastolic，不填 value")
        if fields["systolic"] <= fields["diastolic"]:
            raise ValueError("请核对 systolic 和 diastolic 的顺序")
        if fields.get("heart_rate") is None:
            fields.pop("heart_rate", None)
    elif "value" not in fields or fields.keys() & {"systolic", "diastolic", "heart_rate"}:
        raise ValueError("单项测量请只提供 value")
    fields["note"] = fields.get("note", "").strip()
    fields.setdefault("timezone", _DEFAULT_ZONE)
    fields["measured_at"], fields["time_key"] = _time(fields["measured_at"], _zone(fields["timezone"]))
    for key in ("value", "systolic", "diastolic", "heart_rate"):
        if key in fields:
            fields[key] = float(fields[key])
    return fields


def _record(row: aiosqlite.Row) -> dict:
    data = {k: row[k] for k in row.keys() if k != "time_key" and (row[k] is not None or k == "supersedes")}
    return {**data, "source": "user", "voided": bool(row["voided"])}


def _components(record: dict) -> list[tuple[str, str, float]]:
    if record["metric"] != "blood_pressure":
        return [(record["metric"], record["unit"], record["value"])]
    return [(k, unit, record[k]) for k, unit in (("systolic", "mmHg"), ("diastolic", "mmHg"), ("heart_rate", "bpm")) if k in record]


def _weekday(day: date) -> str:
    return "周" + "一二三四五六日"[day.weekday()]


def _rounded(value: float | None) -> float | None:
    return round(value, 4) if value is not None else None


def _group(key: tuple[str, str, str], readings: dict[date, list[float]], dates: list[date]) -> dict:
    metric, unit, context = key
    daily = []
    means = []
    for day in dates:
        values = readings.get(day, [])
        avg = mean(values) if values else None
        if avg is not None:
            means.append(avg)
        daily.append({"date": day.isoformat(), "weekday": _weekday(day), "count": len(values), "mean": _rounded(avg)})
    # Give each observed day the same weight, regardless of how often the user measured.
    previous = [mean(values) for day, values in readings.items() if day < dates[0]]
    observed = [row["date"] for row in daily if row["count"]]
    current_mean = mean(means)
    previous_mean = mean(previous) if previous else None
    return {
        "metric": metric,
        "unit": unit,
        "context": context,
        "daily": daily,
        "count": sum(row["count"] for row in daily),
        "days_recorded": len(means),
        "missing_days": [row["date"] for row in daily if not row["count"]],
        "first_date": observed[0],
        "last_date": observed[-1],
        "mean": _rounded(current_mean),
        "first": _rounded(means[0]),
        "last": _rounded(means[-1]),
        "change": _rounded(means[-1] - means[0]) if len(means) > 1 else None,
        "previous_mean": _rounded(previous_mean),
        "previous_days_recorded": len(previous),
        "previous_count": sum(len(values) for day, values in readings.items() if day < dates[0]),
        "change_vs_previous": _rounded(current_mean - previous_mean) if previous_mean is not None else None,
    }


class HealthService:
    """调用方传入可信的来源引用。测量时间、入库时间及本地统计日期分别处理。"""

    def __init__(self, db: Database):
        self.db = db

    async def initialize(self) -> None:
        async with self.db.connect() as db:
            await db.executescript(_DDL)

    async def log(self, params: dict, *, source_ref: str) -> dict:
        _validate(params, HEALTH_SCHEMAS["health_log"])
        return await self._write(params, source_ref)

    async def correct(self, params: dict, *, source_ref: str) -> dict:
        """按当前版本的 record_id 局部更新，返回的新 id 用于后续更正。"""
        _validate(params, HEALTH_SCHEMAS["health_correct"])
        return await self._write(params, source_ref)

    async def void(self, params: dict, *, source_ref: str) -> dict:
        """供界面确认后调用。作废记录和旧版本都不再参与统计。"""
        _validate(params, _VOID)
        return await self._write(params, source_ref, voided=True)

    async def _write(self, params: dict, source_ref: str, *, voided: bool = False) -> dict:
        if not isinstance(source_ref, str) or not source_ref.strip():
            raise ValueError("缺少来源 source_ref")
        target = params.get("record_id")
        async with self.db.connect() as db:
            # Serialize read-check-append across processes. A failed write is rolled back on close.
            await db.execute("BEGIN IMMEDIATE")
            original = {}
            if target:
                rows = await db.execute_fetchall("SELECT * FROM health_records WHERE id=?", (target,))
                if not rows or rows[0]["voided"]:
                    raise ValueError("找不到可修改的 record_id")
                original = _record(rows[0])
                if params.get("metric", original["metric"]) != original["metric"]:
                    raise ValueError("更正不能更换指标，请核对 record_id")
                if params.get("timezone", original["timezone"]) != original["timezone"] and "measured_at" not in params:
                    raise ValueError("更正时区请同时提供测量时间")
            fields = _measurement({k: v for k, v in {**original, **params}.items() if k in _FIELDS})
            if target and not voided and all(fields.get(k) == original.get(k) for k in _FIELDS):
                raise ValueError("未提供有效更改")
            payload = {**fields, "supersedes": target, "voided": voided}
            fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
            if "request_id" in params:
                key = "request:" + params["request_id"].strip()
            else:
                key = f"auto:{source_ref}:{fingerprint}"
            replay = await db.execute_fetchall(
                "SELECT payload_hash,record_id FROM health_requests WHERE request_key=?",
                (key,),
            )
            if replay:
                if replay[0]["payload_hash"] != fingerprint:
                    raise ValueError("request_id 已用于不同的记录，请核对提交内容")
                saved = await db.execute_fetchall("SELECT * FROM health_records WHERE id=?", (replay[0]["record_id"],))
                return {"record": _record(saved[0]), "duplicate": True}
            if target and await db.execute_fetchall("SELECT 1 FROM health_records WHERE supersedes=?", (target,)):
                raise ValueError("原记录已被更正或作废，请重新查询")
            duplicate = None
            if not voided:
                candidates = await db.execute_fetchall(_ACTIVE + " AND r.time_key=?", (fields["time_key"],))
                for row in candidates:
                    existing = _record(row)
                    if existing["id"] == target or existing["context"] != fields["context"]:
                        continue
                    if all(existing.get(k) == fields.get(k) for k in _FIELDS) and not target:
                        duplicate = existing
                        break
                    if {k for k, _, _ in _components(existing)} & {k for k, _, _ in _components(fields)}:
                        raise ValueError(f"同一时间已有冲突记录 {existing['id']}，请确认具体时刻或更正原记录")
            if duplicate:
                record = duplicate
            else:
                data = {**payload, "id": uid(), "created_at": now(), "source_ref": source_ref}
                await db.execute(
                    "INSERT INTO health_records(id,metric,unit,context,measured_at,timezone,time_key,value,systolic,diastolic,heart_rate,"
                    "note,created_at,source_ref,supersedes,voided) VALUES(:id,:metric,:unit,:context,:measured_at,:timezone,:time_key,"
                    ":value,:systolic,:diastolic,:heart_rate,:note,:created_at,:source_ref,:supersedes,:voided)",
                    {"value": None, "systolic": None, "diastolic": None, "heart_rate": None, **data},
                )
                record = {**data, "source": "user"}
                record.pop("time_key")
            await db.execute("INSERT INTO health_requests(request_key,payload_hash,record_id) VALUES(?,?,?)", (key, fingerprint, record["id"]))
            await db.commit()
            return {"record": record, "duplicate": bool(duplicate)}

    async def summary(self, params: dict, *, measures: dict[str, str | None] | None = None) -> dict:
        """按本地自然日汇总，逐日均值等权。limit 只截断明细，统计覆盖完整窗口。"""
        _validate(params, HEALTH_SCHEMAS["health_summary"])
        if "days" in params and "start_date" in params:
            raise ValueError("days 与 start_date 不可同时指定")
        metric = params.get("metric")
        if metric:
            units = _UNITS[metric] + (["bpm"] if metric == "blood_pressure" else [])
            if "unit" in params and params["unit"] not in units:
                raise ValueError(f"{metric} 与指定单位不匹配")
            if "context" in params and params["context"] not in _CONTEXTS.get(metric, ["unspecified"]):
                raise ValueError(f"{metric} 与指定测量场景不匹配")
        zone = _zone(params.get("timezone", _DEFAULT_ZONE))
        today = datetime.now(zone).date()
        try:
            end = _day(params["end_date"]) if "end_date" in params else today
            start = _day(params["start_date"]) if "start_date" in params else end - timedelta(days=params.get("days", 7) - 1)
            days = (end - start).days + 1
            if not 1 <= days <= 366:
                raise ValueError("请指定连续 1 到 366 天的日期范围")
            before = start - timedelta(days=days)
            # UTC can fall one day either side of the requested local dates. Exact filtering follows.
            bounds = ((before - timedelta(days=1)).isoformat(), (end + timedelta(days=2)).isoformat())
        except OverflowError as exc:
            raise ValueError("请核对日期范围") from exc
        rows = await self.db.fetchall(_ACTIVE + " AND r.time_key>=? AND r.time_key<?", bounds)
        readings = defaultdict(lambda: defaultdict(list))
        records = []
        for row in rows:
            record = _record(row)
            if measures and len(measures) > 1:
                if record["metric"] not in measures or measures[record["metric"]] not in (None, record["context"]):
                    continue
            if params.get("context", record["context"]) != record["context"]:
                continue
            stamp = row["time_key"]
            day = date.fromisoformat(stamp) if len(stamp) == 10 else datetime.fromisoformat(stamp).astimezone(zone).date()
            if not before <= day <= end:
                continue
            matched = False
            for component, unit, value in _components(record):
                if (metric and metric not in (record["metric"], component)) or params.get("unit", unit) != unit:
                    continue
                readings[component, unit, record["context"]][day].append(value)
                matched = True
            if matched and day >= start:
                # Date-only observations have no chronological order within their local day.
                records.append((day, stamp if len(stamp) > 10 else "", record))
        dates = [start + timedelta(days=i) for i in range(days)]
        ordered = sorted(readings, key=lambda k: (_COMPONENT_ORDER.index(k[0]), k[1], k[2]))
        groups = [_group(key, readings[key], dates) for key in ordered if max(readings[key]) >= start]
        records.sort(key=lambda item: (item[0], item[1], item[2]["created_at"], item[2]["id"]), reverse=True)
        observed = {d for d, _, _ in records}
        return {
            "today": today.isoformat(),
            "weekday": _weekday(today),
            "timezone": zone.key,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "days": days,
            "previous_start_date": before.isoformat(),
            "previous_end_date": (start - timedelta(days=1)).isoformat(),
            "missing_days": [d.isoformat() for d in dates if d not in observed],
            "record_count": len(records),
            "records": [r for _, _, r in records[: params.get("limit", 30)]],
            "groups": groups,
        }

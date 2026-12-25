"""Date-aware plan mutations. The task, time and confirmation are authoritative, not model prose."""
from __future__ import annotations

import asyncio
import re
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from .care_reports import reading
from .tasks import TaskService
from .util import dumps, loads

if TYPE_CHECKING:
    from .care import CareApplication

_DATE = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)")
_WEEKDAY = re.compile(r"(?:星期|周|礼拜)[一二三四五六日天]")


def weekday(day: date) -> str:
    return "周" + "一二三四五六日"[day.weekday()]


def calendar_window(timezone: str, start_date: str | None = None, days: int = 7) -> dict:
    today = datetime.now(ZoneInfo(timezone)).date()
    first = date.fromisoformat(start_date) if start_date else today
    if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 366:
        raise ValueError("日期范围需要 1 到 366 天")
    dates = [first + timedelta(days=i) for i in range(days)]
    return {"today": today.isoformat(), "timezone": timezone,
            "dates": [{"date": day.isoformat(), "weekday": weekday(day)} for day in dates]}


def _step_date(title: str) -> date:
    matches = _DATE.findall(title)
    if len(matches) != 1:
        raise ValueError("每个步骤的标题都需包含一个 YYYY-MM-DD 日期")
    return date.fromisoformat(matches[0])


def _title(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 180:
        raise ValueError("请用简短的日期和具体动作描述步骤")
    day = _step_date(value)
    return _WEEKDAY.sub(weekday(day), value.strip())


def _texts(values: list) -> list[str]:
    if not isinstance(values, list) or any(not isinstance(item, str) or len(item) > 300 for item in values):
        raise ValueError("计划要求和完成标准需为简短的文字列表")
    return values


class CareTaskService(TaskService):
    """The original context builder saves run bindings, so serialize it with check-ins."""

    def __init__(self, db, lock: asyncio.Lock):
        super().__init__(db)
        self.lock = lock

    async def link_previous_checkins(self):
        """Link only an exact model-produced note saved by the same run as a measurement."""
        if await self.db.get_json("care.linked_checkins"):
            return
        tasks = {t["id"]: t for t in await super().list(limit=-1)}
        if tasks:
            rows = await self.db.fetchall(
                """SELECT r.id,r.measured_at,e.data_json FROM health_records r
                   JOIN events e ON e.run_id=r.source_ref AND e.type='tool_call' WHERE r.supersedes IS NULL"""
            )
            dirty = set()
            for row in rows:
                call = loads(row["data_json"], {}).get("tool_call") or {}
                args = call.get("arguments", {})
                if call.get("name") != "task_update" or not isinstance(args, dict):
                    continue
                task = tasks.get(str(args.get("task_id")))
                if not task or not isinstance(args.get("steps"), list):
                    continue
                for step in task["steps"]:
                    if step.get("reading_ids") or not step.get("result") or step["status"] != "completed":
                        continue
                    if row["measured_at"][:10] not in step["title"]:
                        continue
                    if any(isinstance(s, dict) and s.get("id") == step["id"] and s.get("result") == step["result"]
                           and s.get("status") == "completed" for s in args["steps"]):
                        step["reading_ids"] = [row["id"]]
                        dirty.add(task["id"])
            for task_id in dirty:
                await self._save(tasks[task_id])
        await self.db.set_json("care.linked_checkins", True)

    @staticmethod
    def _merge_steps(existing, incoming):
        steps = TaskService._merge_steps(existing, incoming)
        changes = {s["id"]: s for s in incoming}
        for step in steps:
            change = changes.get(step["id"], {})
            if "status" in change:
                step["reading_ids"] = change.get("reading_ids", [])
        return steps

    async def _resolve_readings(self, tasks):
        refs = [s for task in tasks for s in task["steps"] if s.get("reading_ids")]
        ids = set(rid for step in refs for rid in step["reading_ids"])
        if not ids:
            return
        # A reference can span several corrections. Resolve in bulk without a write on read.
        rows = await self.db.fetchall(
            """WITH RECURSIVE versions(root, id) AS (
                  SELECT value,value FROM json_each(?)
                  UNION ALL SELECT v.root,r.id FROM versions v JOIN health_records r ON r.supersedes=v.id
               ) SELECT v.root,r.* FROM versions v JOIN health_records r ON r.id=v.id
               WHERE NOT EXISTS(SELECT 1 FROM health_records n WHERE n.supersedes=r.id)""",
            (dumps(sorted(ids)),),
        )
        current = {row["root"]: {k: row[k] for k in row.keys() if row[k] is not None} for row in rows}
        for step in refs:
            texts = []
            for rid in step["reading_ids"]:
                entry = current.get(rid)
                if not entry or entry["voided"]:
                    texts.append("关联读数已撤销，请核对打卡")
                elif entry["measured_at"][:10] not in step["title"]:
                    texts.append("测量日期已更正，请核对打卡")
                else:
                    texts.append(reading(entry))
            step["result"] = "、".join(texts)

    async def get(self, task_id):
        task = await super().get(task_id)
        await self._resolve_readings([task])
        return task

    async def list(self, **kwargs):
        tasks = await super().list(**kwargs)
        await self._resolve_readings(tasks)
        return tasks

    async def active_context(self, conversation_id, *, run_id=None):
        async with self.lock:
            return await super().active_context(conversation_id, run_id=run_id)

    async def decide(self, task_id, accepted):
        async with self.lock:
            return await super().decide(task_id, accepted)

    async def revise_spec(self, task_id, changes):
        async with self.lock:
            return await super().revise_spec(task_id, changes)


class CarePlans:
    def __init__(self, app: CareApplication):
        self.app = app
        self.lock = asyncio.Lock()

    async def create(self, arguments: dict, run: dict) -> dict:
        raw = arguments.get("steps")
        if not isinstance(raw, list) or not 1 <= len(raw) <= 60:
            raise ValueError("请提供 1 到 60 个带日期的步骤")
        steps = []
        for index, step in enumerate(raw, 1):
            if not isinstance(step, dict):
                raise ValueError("步骤格式无效")
            title = _title(step.get("title", ""))
            steps.append({"id": f"d{index}", "title": title})
        if len({s["title"] for s in steps}) != len(steps):
            raise ValueError("同一日期的同一项任务只能有一步")
        title, goal = arguments.get("title"), arguments.get("goal")
        if not all(isinstance(s, str) and s.strip() for s in (title, goal)):
            raise ValueError("请先确认用户的目标和计划名称")
        async with self.lock:
            for item in await self.app.task_service.list(limit=500):
                if item["status"] not in ("pending", "active", "blocked"):
                    continue
                if run["id"] in item.get("run_ids", []) and item["status"] == "pending":
                    return {"task": item, "duplicate": True}
                if (item["owner_conversation_id"] == run["conversation_id"] and item["goal"] == goal
                        and item["constraints"] == arguments.get("constraints", [])
                        and item["success_criteria"] == arguments.get("success_criteria", [])
                        and [s["title"] for s in item["steps"]] == [s["title"] for s in steps]):
                    return {"task": item, "duplicate": True}
            task = await self.app.task_service.create(
                title=title, goal=goal, steps=steps, status="pending",
                conversation_id=run["conversation_id"], run_id=run["id"],
                constraints=_texts(arguments.get("constraints", [])),
                success_criteria=_texts(arguments.get("success_criteria", [])),
            )
            return {"task": task, "duplicate": False}

    async def update(self, params: dict, run_id: str | None = None, *, expected_steps: list | None = None,
                     readings: list[dict] | None = None) -> dict:
        if set(params) - {"task_id", "steps"}:
            raise ValueError("只能按已有步骤 ID 打卡或调整时段")
        updates = params.get("steps")
        if not isinstance(updates, list) or not updates:
            raise ValueError("请提供要改动的步骤")
        async with self.lock:
            task = await self.app.task_service.get(params["task_id"])
            if task["status"] != "active":
                raise ValueError("请先接受计划，只能更新进行中的计划")
            if expected_steps is not None and task["steps"] != expected_steps:
                raise ValueError("确认期间计划已有变化，请重新查看后再操作")
            by_id = {s["id"]: s for s in task["steps"]}
            today = datetime.now(ZoneInfo(self.app.timezone)).date()
            changes, seen = [], set()
            for patch in updates:
                if not isinstance(patch, dict) or set(patch) - {"id", "title", "status", "result"}:
                    raise ValueError("只允许修改步骤的时段、状态和实际反馈")
                sid = patch.get("id")
                if sid not in by_id or sid in seen:
                    raise ValueError("步骤不存在或重复，请先查询当前计划")
                seen.add(sid)
                current = by_id[sid]
                day = _step_date(current["title"])
                change = dict(patch)
                if "title" in change:
                    title = _title(change["title"])
                    if _step_date(title) != day or day < today or current["status"] in {"completed", "skipped"}:
                        raise ValueError("不要改动日期或重排已过期、有结果的步骤")
                    change["title"] = title
                if "status" in change or "result" in change:
                    status = change.get("status")
                    if status not in {"completed", "skipped", "pending"} or day > today:
                        raise ValueError("只允许更新今天或过去的步骤，未来的打算不能算作打卡")
                    result = change.get("result")
                    if result is not None and (not isinstance(result, str) or len(result) > 1000):
                        raise ValueError("打卡备注请控制在 1000 字以内")
                    if status == "completed" and readings:
                        refs = [r["id"] for r in readings if r["measured_at"][:10] == day.isoformat()]
                        if refs:
                            change.update(reading_ids=refs, result="已记录测量")
                    if status == "pending":
                        change["result"] = None
                    elif current["status"] != status and result is None:
                        change["result"] = "已完成" if status == "completed" else "用户明确跳过"
                if any(current.get(k) != v for k, v in change.items()):
                    changes.append(change)
            if not changes:
                return {"task": task, "duplicate": True}
            saved = await self.app.task_service.update(task["id"], {"steps": changes}, run_id=run_id)
            await self.app.task_service._resolve_readings([saved])
            return {"task": saved, "duplicate": False}

    async def checkin(self, params: dict) -> dict:
        step = {"id": params["step_id"], "status": params["status"]}
        if "result" in params:
            step["result"] = params["result"]
        return await self.update({"task_id": params["task_id"], "steps": [step]})

    async def finish(self, params: dict) -> dict:
        async with self.lock:
            task = await self.app.task_service.get(params["task_id"])
            if task["status"] != "active":
                raise ValueError("只能结束进行中的计划")
            if any((a["status"] in {"active", "paused"} or a.get("last_run_status") in {"pending", "running"})
                   and task["id"] in a["prompt"]
                   for a in (await self.app.automation_list({}))["automations"]):
                raise ValueError("这份计划还有待执行的复盘。请先取消或等复盘结束后再结束计划。")
            return {"task": await self.app.task_service.update(task["id"], {"status": "completed"})}

    async def schedule(self, params: dict) -> dict:
        """Schedule only a confirmed, single review. Never accept a model-supplied automation prompt."""
        when = datetime.fromisoformat(params["run_at"].replace("Z", "+00:00"))
        if when.tzinfo is None or when <= datetime.now(UTC):
            raise ValueError("复盘时间应为带时区的未来时刻")
        instant = when.astimezone(UTC)
        async with self.lock:
            task = await self.app.task_service.get(params["task_id"])
            if task["status"] != "active":
                raise ValueError("只能给已经接受且尚在进行的计划安排复盘")
            for item in (await self.app.automation_list({}))["automations"]:
                if item["status"] not in {"active", "paused"} or task["id"] not in item["prompt"]:
                    continue
                if datetime.fromisoformat(item["schedule"]["run_at"].replace("Z", "+00:00")) == instant:
                    return {"automation": item, "duplicate": True}
            days = [_step_date(step["title"]) for step in task["steps"]]
            prompt = (f"只读复盘。用 task_get 查询任务 {task['id']}，范围 {min(days)} 至 {max(days)}。"
                      "如果任务不再有效，停止。分开已完成、明确跳过、未记录和未到期。只给一个下周建议，等待本人确认。")
            result = await self.app.automation_create({
                "kind": "once", "run_at": when.isoformat(), "timezone": self.app.timezone,
                "title": f"复盘 · {task['title']}", "conversation_id": task["owner_conversation_id"], "prompt": prompt,
            })
            return {**result, "duplicate": False}

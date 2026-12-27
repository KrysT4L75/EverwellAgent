"""Small care-specific adapters over the shared long-term memory service."""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from .agent import ModelClient
from .care_local import engine
from .care_preferences import (
    TOPIC_WORDS,
    TOPICS,
    Preference,
    eligible,
    explicit,
    extract,
    note_request,
    record_topic,
    residual_note,
    slot_in,
    standalone,
    topic_in,
)
from .care_route import READ_ONLY, intent
from .database import Database
from .memory import MemoryService
from .memory_rules import conditional, in_window, note_text, note_window, source_text
from .util import now
from .wiki import scan_knowledge

if TYPE_CHECKING:
    from .care import CareApplication


def feedback(result: dict) -> str:
    value = result["value"]
    if result["status"] == "candidate":
        if result.get("key") == "note":
            return "以后聊到这件事时，要我参考你的这个习惯吗？"
        if result.get("through"):
            return f"只在 {result['starts_on']} 至 {result['through']} 按「{value}」安排吗？到期后会恢复原来的偏好。"
        return f"要记住「{value}」吗？确认后生效。"
    if result["status"] == "active":
        return f"已记住「{value}」。你可以随时撤销。"
    if result["status"] == "already_proposed":
        return "这条偏好已经在等你确认，可在「档案与偏好」查看。"
    if result["status"] == "already_active":
        return f"已在使用「{value}」，没有重复保存。"
    return "这次没有新增偏好。"


class CareMemory(MemoryService):
    def __init__(self, app: CareApplication, general: MemoryService):
        catalog = general.catalog
        if catalog.path.parent != app.settings.data_dir.parent:
            catalog = Database(app.settings.data_dir.parent / "memory-index.sqlite")
        super().__init__(
            app.db, workspace="ChronicalCare", catalog=catalog,
            embedding=general.search.embedding if getattr(general.search.embedding, "local", False) else None,
            reranker=general.search.reranker,
        )
        self.app = app
        self.lock = asyncio.Lock()
        self.last_reflection_id = ""
        self.discovery = True

    async def initialize(self) -> None:
        await super().initialize()
        self.discovery = await self.db.get_json("care.preference_discovery", True) is True

    async def set_discovery(self, params: dict) -> dict:
        if type(params.get("enabled")) is not bool:
            raise ValueError("请选择是否自动发现偏好")
        async with self.lock:
            await self.db.set_json("care.preference_discovery", params["enabled"])
            self.discovery = params["enabled"]
        return {"discovery": self.discovery}

    def today(self) -> date:
        return datetime.now(ZoneInfo(self.app.timezone)).date()

    async def active_preferences(self) -> list[dict]:
        return [m for m in await self._items("active") if m.get("core_key") and m.get("preference") and m.get("review")
                and not any(m.get("risk_flags", {}).values())]

    @staticmethod
    def effective(items: list[dict], day: str) -> dict[str, dict]:
        result = {}
        priorities = {}
        weekday = date.fromisoformat(day).weekday()
        for item in items:
            meta = item["preference"]
            if not item.get("core_key") or not in_window(meta, day) or meta.get("weekday") not in (None, weekday):
                continue
            # An explicit short-term constraint overrides a weekday habit,
            # and either overrides the normal default for this topic only.
            priority = (bool(meta.get("through")), meta.get("weekday") is not None, item["updated_at"])
            if meta["scope"] not in result or priority > priorities[meta["scope"]]:
                result[meta["scope"]] = item
                priorities[meta["scope"]] = priority
        return result

    async def core_entries(self) -> dict[str, str]:
        selected = self.effective(await self.active_preferences(), self.today().isoformat())
        return {key: row["content"] for key, row in selected.items()}

    async def core_entries_detailed(self) -> list[dict]:
        return [{"key": k, "value": v} for k, v in (await self.core_entries()).items()]

    async def render_core(self) -> str:
        selected = self.effective(await self.active_preferences(), self.today().isoformat())
        lines = []
        for item in selected.values():
            meta = item["preference"]
            period = f"（仅至 {meta['through']}）" if meta.get("through") else ""
            lines.append(f"- {item['title']}{period} · {item['content']}")
        return "\n".join(lines)

    async def recall(self, query: str, *, local_only: bool = False) -> str:
        if engine.get() == "qwen":
            return ""
        return await super().recall(query, day=self.today().isoformat(), local_only=local_only or intent.get() in READ_ONLY)

    async def update_core(self, key: str, value: str) -> dict[str, str]:
        if key.endswith(".temporary"):
            return await self.core_entries()
        return await super().update_core(key, value)

    async def _source_verified(self, item: dict) -> bool:
        meta = item.get("preference", {})
        if not meta or meta.get("content") != item["content"] or any(scan_knowledge(item["content"]).values()):
            return False
        if item.get("source_type") == "plan_edits":
            return (item.get("core_key") == Preference(meta["scope"], meta["content"], weekday=meta.get("weekday")).key
                    and await self.app.plans.verify_edits(meta))
        if item.get("source_type") != "run":
            return False
        row = await self.db.fetchone("SELECT id,user_message,source,conversation_id,created_at FROM runs WHERE id=?", (item["source_ref"],))
        if not row or row["source"] == "automation" or row["conversation_id"] != meta.get("conversation_id"):
            return False
        quote = meta.get("quote", "")
        if not quote or quote not in row["user_message"] or not eligible(row["user_message"]):
            return False
        if not item.get("core_key") and meta.get("scope") == "note":
            observed = date.fromisoformat(meta["observed_on"])
            expected = residual_note(quote, observed) if meta.get("residual") else note_text(quote)
            return (quote == row["user_message"] and item["content"] == item["summary"] == expected
                    and meta.get("origin") in ("explicit", "model", "inferred")
                    and meta.get("summary") == item["summary"]
                    and meta.get("title") == item["title"]
                    and note_window(row["user_message"], date.fromisoformat(meta["observed_on"]))
                    == (meta.get("starts_on"), meta.get("through")))
        if meta["origin"] == "followup":
            linked = await self._followup(dict(row))
            if not linked or linked[1] != meta["previous_run"]:
                return False
            choices = [linked[0]]
        else:
            choices = extract(row["user_message"], date.fromisoformat(meta["observed_on"]), grounded=meta["origin"] == "model")
        return any(p.key == item["core_key"] and all(meta.get(k) == v for k, v in asdict(p).items()) for p in choices)

    async def list(self) -> dict:
        async with self.lock:
            data = await super().list()
            data["discovery"] = self.discovery
            data["active"] = [m for m in data["active"] if m.get("preference") and m.get("review")]
            data["active_count"] = len(data["active"])
            selected = self.effective(data["active"], self.today().isoformat())
            for item in data["active"]:
                item["effective"] = (selected.get(item["preference"]["scope"]) == item if item.get("core_key")
                                     else in_window(item["preference"], self.today().isoformat()))
            return data

    async def _checked(self, params: dict) -> dict:
        item = await self.get(params["memory_id"], touch=False)
        if type(params.get("revision")) is not int or params["revision"] != item["revision"]:
            raise ValueError("偏好已更改，请刷新后重新选择")
        if item["status"] != params.get("expected_status", item["status"]) or item["status"] not in ("candidate", "active"):
            raise ValueError("这条偏好已处理或过期")
        return item

    async def _enable(self, item: dict, decision: str) -> dict:
        if item["status"] != "candidate":
            raise ValueError("来源已变更或无法核对，不能启用这条偏好")
        if item.get("core_key"):
            prior = await self._find_core_active(item["core_key"])
            if (prior and prior["id"]) != item.get("supersedes_id"):
                raise ValueError("原来的偏好已发生变化，请重新提出")
        return await self._activate(item["id"], {"reviewer": "user", "decision": decision}, revision=item["revision"])

    async def decide(self, params: dict, accept: bool) -> dict:
        async with self.lock:
            await self._expire()
            item = await self._checked(params)
            if accept:
                saved = await self._enable(item, "confirmed")
            else:
                reason = "declined" if item["status"] == "candidate" else "disabled"
                saved = await self.quarantine(item["id"], reason)
                if reason == "disabled":
                    pending = (await self._find_core_candidate(item["core_key"]) if item.get("core_key") else
                               next((p for p in await self._items("candidate") if p.get("supersedes_id") == item["id"]), None))
                    if pending:
                        await self.quarantine(pending["id"], "base_disabled")
        if accept and saved.get("source_type") == "plan_edits" and saved["preference"].get("weekday") is not None:
            # Another independently supported weekday may have been waiting
            # behind the one visible card. Only ask again after acceptance.
            try:
                await self.refresh_suggestion()
            except Exception as exc:
                logging.getLogger(__name__).warning("Follow-up suggestion unavailable (%s)", type(exc).__name__)
        return {"memory": saved}

    async def undo(self, params: dict) -> dict:
        """Undo a direct communication change. Reinstating a prior version is itself audited."""
        async with self.lock:
            item = await self._checked(params)
            if item["status"] != "active" or item.get("review", {}).get("decision") != "explicit_request":
                raise ValueError("只能撤销最近直接记住的交流偏好")
            if await self._find_core_candidate(item["core_key"]):
                raise ValueError("请先处理这项偏好待确认的修改")
            if not item["supersedes_id"]:
                return {"memory": await self.quarantine(item["id"], "undone")}
            old = await self.get(item["supersedes_id"], touch=False)
            if old["status"] != "superseded" or old["replaced_by_id"] != item["id"] or not await self._source_verified(old):
                raise ValueError("之前的版本已无法核对，请在档案中停用")
            restored = await self.create(
                title=old["title"], summary=old["summary"], content=old["content"], source_ref=old["source_ref"],
                applicability=old["applicability"], core_key=old["core_key"], source_type=old["source_type"],
                preference=old["preference"], supersedes_id=item["id"], reason="undo",
            )
            return {"memory": await self._enable(restored, "restored")}

    async def _context(self, topic: str) -> dict:
        """Counts are context only. Never derive a time from log timestamps or missing check-ins."""
        if not topic:
            return {}
        tasks = await self.app.task_service.list(status="active", limit=50)
        steps = sum(record_topic(s["title"]) == topic for task in tasks for s in task["steps"])
        today = self.today()
        row = await self.db.fetchone(
            """SELECT count(*) AS n FROM health_records r WHERE metric=? AND voided=0
               AND substr(measured_at,1,10) BETWEEN ? AND ?
               AND NOT EXISTS(SELECT 1 FROM health_records n WHERE n.supersedes=r.id)""",
            (topic, str(today - timedelta(days=29)), str(today)),
        )
        return {"steps": steps, "records": row["n"]}

    async def _followup(self, run: dict) -> tuple[Preference, str, dict] | None:
        """Only resolve an omitted subject from the immediately preceding turn of this thread."""
        text = run["user_message"]
        if not slot_in(text) or not re.search("整理|记录|录入|登记", text) or any(re.search(p, text) for p in TOPIC_WORDS.values()):
            return None
        remaining = re.sub(
            r"对我来说|我|个人|觉得|平时|通常|一般|习惯|喜欢|比较|更|最|还是|在|才有空|才有时间|方便|顺手|整理|记录|录入|登记|这些|它|都|一点|[，。！,\s]",
            "", text,
        )
        if not slot_in(remaining) or slot_in(remaining) != remaining:
            return None
        prior = await self.db.fetchone(
            """SELECT id,user_message,status,source,created_at FROM runs WHERE conversation_id=? AND created_at<?
               ORDER BY created_at DESC LIMIT 1""", (run["conversation_id"], run["created_at"]),
        )
        if not prior or prior["source"] == "automation" or prior["status"] != "completed":
            return None
        if datetime.fromisoformat(run["created_at"]) - datetime.fromisoformat(prior["created_at"]) > timedelta(minutes=45):
            return None
        subject = prior["user_message"]
        topic = topic_in(subject)
        unrelated = re.search("家人|朋友|爸|妈|父亲|母亲|孩子|别人|示例|假设|别记|不要记", subject)
        if not topic or not re.search("记录|整理|计划|指标", subject) or unrelated:
            return None
        options = extract(text + TOPICS[topic], self.today())
        if len(options) != 1 or options[0].scope != "routine." + topic or options[0].through:
            return None
        context = await self._context(topic)
        return (options[0], prior["id"], context) if any(context.values()) else None

    async def from_run(self, run: dict, pref: Preference, *, origin: str, quote: str = "",
                       context: dict | None = None, previous_run: str = "") -> dict:
        text = run["user_message"]
        if run.get("source") == "automation" or not eligible(text):
            raise ValueError("这条内容不适合作为偏好")
        direct = origin == "explicit" and explicit(text) and pref.category == "communication" and not pref.through
        meta = {
            **asdict(pref), "origin": origin, "conversation_id": run["conversation_id"],
            "observed_on": self.today().isoformat(), "quote": quote or text, "previous_run": previous_run,
            "context": context if context is not None else await self._context(topic_in(text)),
        }
        async with self.lock:
            return await self._offer(pref, meta, "run", run["id"], direct=direct)

    async def _offer(self, pref: Preference, meta: dict, source: str, ref: str, *, direct: bool = False) -> dict:
        await self._expire()
        prior = await self._find_core_active(pref.key)
        pending = await self._find_core_candidate(pref.key)
        result = {"key": pref.key, "value": pref.content, "starts_on": pref.starts_on, "through": pref.through}

        def same(item: dict | None) -> bool:
            return bool(item and all(item.get("preference", {}).get(k) == v for k, v in asdict(pref).items()))

        if same(prior):
            if pending and meta["origin"] == "explicit":
                await self.quarantine(pending["id"], "retained_current")
            return {**result, "status": "already_active", "id": prior["id"]}
        if meta["origin"] != "explicit":
            if not self.discovery:
                return {**result, "status": "suppressed"}
            rejected = await self._items("quarantined")
            if any(same(item) for item in rejected) or pending and not same(pending):
                return {**result, "status": "suppressed"}
            if same(pending) and pending["source_ref"] != ref:
                return {**result, "status": "already_proposed", "id": pending["id"]}
            # A slow reflection must not turn a newer explicit choice back into a proposal.
            if prior and source == "run":
                row = await self.db.fetchone("SELECT created_at FROM runs WHERE id=?", (ref,))
                if not row or row["created_at"] <= prior["updated_at"]:
                    return {**result, "status": "suppressed"}
        fields = dict(title=pref.label, summary=pref.content, content=pref.content,
                      source_type=source, source_ref=ref, reason=meta["origin"], preference=meta)
        if not pending:
            pending = await self.create(**fields, core_key=pref.key, applicability=pref.label,
                                        supersedes_id=prior["id"] if prior else None)
        elif not same(pending) or direct or (meta["origin"] == "explicit" and pending["source_ref"] != ref):
            pending = await self.update(pending["id"], **fields)
        if direct:
            await self._enable(pending, "explicit_request")
        return {**result, "id": pending["id"], "status": "active" if direct else "candidate"}

    async def refresh_suggestion(self) -> None:
        """Bounded to one actionable proposal, produced only after an approved time edit."""
        async with self.lock:
            for pending in await self._items("candidate"):
                if pending.get("source_type") == "plan_edits":
                    if await self._source_verified(pending):
                        return
                    pending.update(status="archived", archive_reason="evidence_changed", updated_at=now())
                    await self._save(pending)
            if not self.discovery:
                return
            await self._expire()
            for pref, edits in await self.app.plans.edit_patterns():
                if await self._find_core_active(pref.scope + ".temporary"):
                    continue
                meta = {**asdict(pref), "origin": "plan_edits", "edits": edits}
                result = await self._offer(pref, meta, "plan_edits", edits[0]["task_id"])
                if result["status"] == "candidate":
                    return

    async def offer_note(self, run: dict, *, origin: str, note: dict | None = None, residual: bool = False) -> dict:
        """Unstructured observations never become a scheduling default or a health record."""
        text = run["user_message"]
        today = self.today()
        period = note_window(text, today)
        note = note or {}
        quote = note.get("quote", text if origin != "model" else "")
        quote = source_text(text, quote)
        if not eligible(text) or not standalone(text) or run.get("source") == "automation" or not period or not quote:
            raise ValueError("找不到对应的本人原话")
        # A model-supplied summary can drop an exception or invent a fact.
        # For these short messages the original words make a better cue.
        content = summary = residual_note(text, today) if residual else note_text(text)
        if not content:
            raise ValueError("请说明希望记住的内容")
        title = str(note.get("title") or "").strip()[:80]
        if not title or title not in content:
            title = "有条件的习惯" if conditional(content) else "个人习惯"
        meta = {
            "scope": "note", "origin": origin, "quote": quote, "title": title, "content": content, "summary": summary,
            "residual": residual,
            "conversation_id": run["conversation_id"], "observed_on": today.isoformat(),
            "starts_on": period[0], "through": period[1],
        }
        response = {"key": "note", "value": summary, "starts_on": period[0], "through": period[1]}
        async with self.lock:
            await self._expire()
            if origin != "explicit" and not self.discovery:
                return {**response, "status": "suppressed"}
            saved = await self.propose_note(
                title=title, summary=summary, content=content, run_id=run["id"], preference=meta, reason=origin,
            )
            status = saved["status"]
            if status == "quarantined":
                status = "suppressed"
            elif status == "active":
                status = "already_active"
            elif saved["source_ref"] != run["id"]:
                status = "already_proposed"
            return {**response, "status": status, "id": saved["id"]}

    def offline_note(self, text: str) -> bool:
        return (self.discovery and eligible(text) and standalone(text) and bool(note_window(text, self.today()))
                and bool(re.search(r"我.{0,12}(习惯|喜欢|通常|平时|每次|一直|往往)|每逢|每次.{1,12}我|我.{0,20}才会|只有.{1,20}才", text))
                and bool(re.search(r"复诊|就诊|看病|医生|记录|血压|血糖|饮食|饭|健康|整理|体重|运动|看图|趋势|报告|图表|折线|回答|回复|解释|检查",
                                   text))
                and not re.search("不习惯|不喜欢|不想|今天|测量|提醒", text))

    async def reflect_run(self, run: dict) -> list[str]:
        text = run["user_message"]
        if (run.get("source") or run.get("mode") == "plan" or engine.get() == "qwen" or self.app.settings.model_demo
                or not eligible(text) or not standalone(text)):
            return []
        if not self.discovery and not explicit(text):
            return []
        if any(item["source_ref"] == run["id"] for item in await self._items("active", "candidate", "quarantined")):
            return []
        choices = extract(text, self.today())
        origin = "explicit" if explicit(text) else "inferred"
        quote = ""
        if not choices:
            if note_request(text, self.today()):
                result = await self.offer_note(run, origin="explicit")
                return [result["id"]] if result["status"] == "candidate" else []
            if linked := await self._followup(run):
                pref, previous, context = linked
                result = await self.from_run(run, pref, origin="followup", context=context, previous_run=previous)
                return [result["id"]] if result["status"] == "candidate" else []
            if (not self._worth_reflecting(text) or self.last_reflection_id == run["id"]
                    or not note_window(text, self.today())):
                return []
            config = await self.app._active_model_config()
            if not config.get("api_key"):
                return []
            self.last_reflection_id = run["id"]

            async def model(prompt: str) -> str:
                reply = await asyncio.wait_for(ModelClient(self.app.settings, config).complete(
                    [{"role": "user", "content": prompt}], [], [],
                ), timeout=8)
                await self.app._record_auxiliary_usage(run, "care_preference_reflection", reply.usage, config)
                return reply.content or "{}"

            payload = await self.reflection_payload(
                user_text=text, assistant_text="", model=model,
                guidance=(
                    "仅提取一条用户本人的习惯，保留适用条件。无需预定义主题。不要输出 core_updates。"
                    "只依据用户原话，quote 是原文连续片段。不要猜测病情、治疗、测量值和完成情况。"
                    "否定、举例、单次事件、不确定时返回 {}。"
                ),
            )
            notes = payload.get("memories")
            note = notes[0] if isinstance(notes, list) and notes and isinstance(notes[0], dict) else {}
            quote = note.get("quote", payload.get("quote"))
            if not isinstance(quote, str) or len(quote.strip()) < 4 or quote not in text:
                return []
            supported = extract(quote, self.today(), grounded=True)
            choices = [p for p in extract(text, self.today(), grounded=True) if p in supported and not p.through][:1]
            origin = "model"
            if not choices:
                if not all(isinstance(note.get(k), str) and note[k].strip() for k in ("title", "content", "quote")):
                    return []
                if not isinstance(note.get("summary", ""), str) or not self._worth_reflecting(text):
                    return []
                result = await self.offer_note(run, origin=origin, note=note)
                return [result["id"]] if result["status"] == "candidate" else []
        results = [await self.from_run(run, p, origin=origin, quote=quote) for p in choices]
        return [r["id"] for r in results if r["status"] in ("candidate", "active")]

    def _worth_reflecting(self, text: str) -> bool:
        # Vocabulary for scheduling no longer decides which preferences the model can learn.
        return (len(text) >= 8 and not re.search("今天|谢谢|算了|这次|本次|我想问|随便聊|开玩笑", text)
                and (self.should_reflect(text, "") or bool(re.search(r"才能|才有|才坐得|才腾得|我会先|我总会", text))))

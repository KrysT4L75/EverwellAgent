"""An explicit capability boundary for the care workspace, kept out of the general tool registry."""
from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from .agent import ToolExecutor, _definition
from .care_checks import (
    check_consent,
    clinical_question,
    declines_log,
    existing_checkin,
    glucose_needs_unit,
    measurement_date,
    missing_action,
    plan_confirmation,
    reading_request,
    validate_reading,
)
from .care_local import EDIT, LOCAL_TOOLS, WRITE, engine, local_history, measurement_metric
from .care_memory import feedback
from .care_plans import weekday
from .care_preferences import slot_in
from .care_reports import FIGURES_ONLY, REVIEW, STATES, VISIT, figures, progress, reading, requested_measures, summary_scope, visit_sheet
from .care_route import READ_ONLY, intent
from .health import HEALTH_SCHEMAS
from .util import dumps

_STR = {"type": "string"}
_NUM = {"type": "integer"}
_TEXTS = {"type": "array", "items": _STR}
_TASK = {"task_id": _STR}
_STEPS = {"type": "array", "items": {"type": "object", "properties": {"title": _STR}, "required": ["title"]}}
_CHANGES = {"type": "array", "items": {"type": "object", "properties": {
    "id": _STR, "title": _STR, "status": {"type": "string", "enum": ["completed", "skipped", "pending"]},
    "result": _STR,
}, "required": ["id"]}}
_MEASUREMENTS = {
    "health_log": "保存用户明确提供的一次实际测量。血压两数用 systolic/diastolic，其余用 value。血糖须有单位与场景。",
    "health_correct": "用户明确要求纠错时先查 health_summary 找原记录，再传 record_id 和变化项，需批准。",
    "health_summary": "本地查询有效记录、日均、缺失天、上期对比，单位和场景分组。趋势用 limit=0，纠错前查原值。",
}
_TOOLS = [
    _definition("get_current_time", "按用户时区查看现在、今天日期和星期。", {}),
    _definition("care_calendar", "本地日历，核对起始日及之后的连续日期和星期。", {"start_date": _STR, "days": _NUM}),
    _definition("skill_read", "复诊或就诊摘要前读取 visit-review。日常管理规则已加载。", {"name": _STR}, ["name"]),
    _definition("medication_status", "只读某天用药提醒和已服、跳过或未登记状态。day 为 YYYY-MM-DD，默认今天。", {"day": _STR}),
    _definition("task_list", "查找本人其他会话中的计划。", {"status": _STR}),
    _definition("task_get", "查看计划当前真实步骤及其 ID、日期、现有结果。", _TASK, ["task_id"]),
    _definition("task_create", "创建一份待接受的计划，每个步骤 title 必须包含 YYYY-MM-DD 日期、时段、动作。", {
        "title": _STR, "goal": _STR, "steps": _STEPS, "constraints": _TEXTS, "success_criteria": _TEXTS,
    }, ["title", "goal", "steps"]),
    _definition("task_update", "仅更新目标日期的现有步骤。改时段传原 id 和带原日期的新 title，打卡传 id、status、result。", {
        **_TASK, "steps": _CHANGES,
    }, ["task_id", "steps"]),
    _definition("core_memory_update", "提交用户原话中的一项个人偏好。记录时段用 routine，含条件或其他习惯用 note 并引用本人原话。"
                "只按实际返回状态说明是否生效。", {
        "key": {"type": "string", "enum": ["routine", "diet", "activity", "communication", "note"]}, "value": _STR,
    }, ["key", "value"]),
    _definition("care_profile_update", "仅本人明确要求建档/改档时提交。数组是更新后的完整字段，需确认。", {
        "conditions": _TEXTS, "goals": _TEXTS, "notes": _STR, "timezone": _STR,
    }),
    _definition("automation_list", "查看已有复盘和时间，新增前先查重。", {}),
    _definition("automation_create", "只为进行中的计划安排一次复盘，需用户批准。run_at 为含时区的 ISO 时间。", {
        **_TASK, "run_at": _STR,
    }, ["task_id", "run_at"]),
    _definition("guideline_search", "查询内置权威医学资料。传具体问题和共病条件，不要带姓名。无证据需说明。", {
        "query": _STR, "limit": _NUM,
    }, ["query"]),
    *[{"type": "function", "function": {"name": name, "description": desc, "parameters": HEALTH_SCHEMAS[name]}}
      for name, desc in _MEASUREMENTS.items()],
]
_READ = {"task_get", "task_list", "skill_read", "health_summary", "guideline_search", "get_current_time",
         "automation_list", "care_calendar", "medication_status"}
_APPROVAL = {
    "automation_create": "同意给这份计划安排一次本地复盘吗？",
    "health_log": "请核对测量时间、读数和单位，确认后才会记入健康记录。",
    "health_correct": "同意更正这条健康记录吗？原始版本将保留。",
    "care_profile_update": "将这些信息保存到本机的个人健康档案？",
}
_DATE_LABEL = re.compile(
    r"(?<!\d)(?:(\d{4})[-年/])?(\d{1,2})[-月/](\d{1,2})日?([ \t]*[（(]?\s*)(?:周|星期|礼拜)[一二三四五六日天]"
)


def source_links(results: list[dict]) -> str:
    """Links come from the local corpus, never from a generated URL."""
    refs = list(dict.fromkeys(
        f"[{item['source']} · {item['section']}]({item['url']})" for item in results
    ))
    return "\n\n资料来源  " + "、".join(refs[:4]) if refs else ""


def align_weekdays(text: str, year: int) -> str:
    def align(match):
        try:
            day = date(int(match[1] or year), int(match[2]), int(match[3]))
        except ValueError:
            return match[0]
        return re.sub(r"(?:周|星期|礼拜)[一二三四五六日天]$", weekday(day), match[0])

    return _DATE_LABEL.sub(align, text)


def _task_view(task: dict) -> dict:
    return {
        **{key: task[key] for key in ("id", "title", "goal", "status", "constraints", "success_criteria")},
        "steps": [{k: s[k] for k in ("id", "title", "status", "result")} for s in task["steps"]],
    }


def _compact_summary(data: dict) -> dict:
    """Bound model context for long periods. Full observations stay available through the UI."""
    for record in data["records"]:
        for key in ("source_ref", "created_at", "supersedes", "voided"):
            record.pop(key, None)
    for item in [data, *data["groups"]]:
        item["missing_count"] = len(item["missing_days"])
        if data["days"] > 31:
            del item["missing_days"]
        if "daily" in item:
            item["daily"] = [row for row in item["daily"] if row["count"]][-14:]
    data["daily_scope"] = "每组仅列最后14个有记录的日期，统计量覆盖整个请求区间，先求日均再等权平均。"
    return data


_QUANTITY = re.compile(
    r"(?<!\d)(\d+(?:\.\d+)?)\s*(?:[到至～~-]\s*(\d+(?:\.\d+)?)\s*)?"
    r"(分钟|小时|秒|天|周|毫克|克|千克|毫升|杯|片|粒|针|单位|次|%|mg/dL|mmol/L|mmHg|mg|kg|ml|g)", re.I,
)


def unsupported_quantity(text: str, cards: list[dict]) -> bool:
    """Reject extra numeric instructions that are absent from retrieved source excerpts."""
    def quantities(value):
        return {(n, unit.lower()) for a, b, unit in _QUANTITY.findall(value) for n in (a, b) if n}

    return bool(quantities(text) - quantities("\n".join(item["summary"] for item in cards)))


class CareExecutor(ToolExecutor):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.citations: list[dict] = []
        self.evidence: dict | None = None
        self.successes: set[str] = set()
        self.failed: set[str] = set()
        self.rechecked = False
        self.receipts: list[str] = []
        self.tasks: dict[str, dict] = {}
        self.windows: list[dict] = []
        self.loaded_records: dict[str, dict] = {}
        self.match_count = 0
        self.denied: set[str] = set()
        self.task_dates: list[str] = []
        self.logged: list[dict] = []

    def tool_definitions(self, mode: str) -> tuple[list[dict], list[dict]]:
        if intent.get() == "clarify_unit":
            return [], []
        allowed = _READ | {"task_create"} if mode == "plan" else None
        if intent.get() in READ_ONLY:
            allowed = _READ
            if intent.get() in ("help", "hold"):
                allowed = set()
        if engine.get() == "qwen":
            allowed = LOCAL_TOOLS if allowed is None else allowed & LOCAL_TOOLS
        return [t for t in _TOOLS if allowed is None or t["function"]["name"] in allowed], []

    def activate_tools(self, query: str, mode: str) -> dict:
        names = [t["function"]["name"] for t in self.tool_definitions(mode)[0] if t["function"]["name"] in query.split()]
        return {"activated": names, "matching_count": len(names), "message": "慢病工具已直接提供。"}

    async def execute(self, run_id, name, arguments, call_id, *, mode="normal"):
        try:
            result = await self._execute_one(run_id, name, arguments, call_id, mode)
        except Exception:
            self.failed.add(name)
            raise
        self.successes.add(name)
        return result

    async def _approve_once(self, run_id, call_id, name, review, reason):
        if name in self.denied:
            raise PermissionError("本人已拒绝，不再重复请求")
        try:
            await self._require_approval(run_id, call_id, name, review, reason)
        except PermissionError:
            self.denied.add(name)
            raise

    async def _execute_one(self, run_id, name, arguments, call_id, mode):
        if name not in {t["function"]["name"] for t in self.tool_definitions(mode)[0]}:
            raise PermissionError("当前工作区或计划模式不提供此操作")
        app = self.services
        run = (await app.run_get({"run_id": run_id}))["run"]
        if run.get("source") == "automation" and name not in _READ:
            raise PermissionError("定时复盘只读取已有记录")
        prompt = run["user_message"]
        if name not in _READ:
            check_consent(name, prompt)
            if name == "task_update" and "health_log" in self.denied:
                raise PermissionError("用户拒绝了保存，请不要继续更新相关计划")
            if name == "task_update" and re.search(r"保存读数|记下读数|记录数值", prompt) and "health_log" not in self.successes:
                raise ValueError("先按本人要求保存测量，保存成功后再进行打卡")
        if name == "skill_read":
            if arguments.get("name") not in ("chronic-care", "visit-review"):
                raise PermissionError("仅可读取慢病管理技能")
            return dumps(await app.tool_call(name, {"name": arguments["name"], "scope": "project"}, run_id=run_id, mode=mode))
        if name == "get_current_time":
            local = datetime.now(ZoneInfo(app.timezone))
            return dumps({"timezone": app.timezone, "iso": local.isoformat(timespec="minutes"), "weekday": weekday(local.date())})
        if name == "medication_status":
            return dumps(await app.medication.status(arguments))
        if name == "care_calendar":
            return dumps(await app.calendar(arguments))
        if name == "guideline_search":
            # A paraphrase can omit a comorbidity, age restriction or drug. Keep original wording for clinical questions.
            query = prompt if clinical_question(prompt) else arguments["query"]
            results = await app.search({"query": query[:2000], "limit": 4})
            self.evidence = results
            self.citations.extend(results["results"])
            return dumps(results)
        if name == "health_summary":
            args = {**arguments, "limit": min(30, int(arguments.get("limit", 10)))}
            args.pop("format", None)  # Some clients send a display preference. The service always returns JSON.
            if "health_correct" not in self.successes:
                args = summary_scope(prompt, args)
            summary = await app.health.summary({"timezone": app.timezone, **args}, measures=requested_measures(prompt))
            self.windows.append({k: summary[k] for k in ("start_date", "end_date", "timezone")} |
                                {k: args[k] for k in ("metric", "unit", "context") if k in args})
            self.match_count = summary["record_count"]
            self.loaded_records.update({r["id"]: r for r in summary["records"]})
            return dumps(_compact_summary(summary))
        if name == "health_correct" and arguments.get("record_id") not in self.loaded_records:
            raise ValueError("请先调用 health_summary，按日期、指标和原数值核对当前记录")
        if name in _APPROVAL:
            review = dict(arguments)
            if name in ("health_log", "health_correct"):
                messages = (await app.conversation_get({"conversation_id": run["conversation_id"]}))["messages"]
                local = engine.get() == "qwen"
                user = [m["content"] for m in messages if m["role"] == "user" and m.get("name") not in ("care_review", "care_local")
                        and (m.get("name") == "care_qwen") == local]
                current = reading_request(prompt) if name == "health_log" else prompt
                prev = user[-2] if len(user) > 1 and current == prompt else ""
                if local:
                    tail = local_history(messages)
                    prev = tail[0]["content"] if len(tail) == 3 and current == prompt else ""
                    metric = measurement_metric(prev + current)
                    if name == "health_correct":
                        original = self.loaded_records[arguments["record_id"]]
                        if (declines_log(current) or not EDIT.search(current) or self.match_count != 1
                                or len(self.loaded_records) != 1 or original["metric"] != metric):
                            raise ValueError("请明确要更正的唯一一条记录")
                        numeric = {"value", "systolic", "diastolic", "heart_rate"}
                        if not numeric.intersection(arguments) or any(
                            k not in numeric | {"record_id", "request_id"} and v != original.get(k) for k, v in arguments.items()
                        ):
                            raise ValueError("本机对话仅更正读数，其他字段请在指标页核对")
                    else:
                        if prev:
                            check_consent(name, prev)
                        if not WRITE.search(prev + current) or EDIT.search(current) or re.search("查|看看|举例|假设|取消|不用|别记", current):
                            raise ValueError("请明确要求保存这次测量")
                        if not metric or arguments.get("metric") != metric or (arguments.get("note") and arguments["note"] not in prev + current):
                            raise ValueError("请在指标页核对测量类型和备注")
                        if metric == "weight":
                            pattern = {"kg": "kg|千克|公斤", "lb": "lb|磅"}.get(arguments.get("unit"))
                            if not pattern or not re.search(pattern, prev + current, re.I):
                                raise ValueError("请先确认体重单位")
                validate_reading(arguments, current, prev)
                if name == "health_log":
                    text = prev + "\n" + current if local and prev else current
                    arguments = measurement_date(arguments, text, prev, datetime.now(ZoneInfo(app.timezone)).date(), require_one=local)
                    review = dict(arguments)
            if name == "health_correct":
                review["original"] = reading(self.loaded_records[arguments["record_id"]])
            await self._approve_once(run_id, call_id, name, review, _APPROVAL[name])
        if name in ("health_log", "health_correct"):
            args = dict(arguments)
            args.pop("request_id", None)
            if name == "health_log":
                args.setdefault("timezone", app.timezone)
                result = await app.health.log(args, source_ref=run_id)
                self.logged.append(result["record"])
            else:
                result = await app.health.correct(args, source_ref=run_id)
            verb = "已有相同记录，未重复添加" if result["duplicate"] else ("已更正" if name == "health_correct" else "已记录")
            self.receipts.append(f"{verb}　{reading(result['record'])}。")
            return dumps(result)
        if name == "care_profile_update":
            result = await app.profile_update(arguments)
            self.receipts.append("已按你确认的内容更新本机档案。")
            return dumps(result)
        if name == "core_memory_update":
            result = await app.propose_preference(arguments["key"], arguments["value"], run)
            self.receipts.append(feedback(result))
            return dumps(result)
        if name == "task_list":
            tasks = await app.task_service.list(limit=100, status=arguments.get("status"))
            return dumps({"tasks": [{k: t[k] for k in ("id", "title", "goal", "status")} for t in tasks[:30]]})
        if name in {"task_get", "task_create", "task_update"}:
            if name == "task_create":
                result = await app.plans.create(arguments, run)
                planned = result["task"]
                if planned["status"] == "pending":
                    self.receipts.append(f"「{planned['title']}」共 {len(planned['steps'])} 步，等你确认后开始。接受计划不会自动设置提醒。")
                else:
                    self.receipts.append("这份计划已经在进行中，未重复创建。")
            elif name == "task_update":
                before = self.tasks.get(arguments["task_id"])
                if not before:
                    raise ValueError("请先用 task_get 核对步骤日期和当前状态")
                changes = plan_confirmation(before["steps"], arguments["steps"])
                if changes:
                    await self._approve_once(run_id, call_id, name, {"task_id": before["id"], "changes": changes},
                                             "同意调整这些计划步骤吗？其余日期保持不变。")
                result = await app.plans.update(arguments, run_id, expected_steps=before["steps"], readings=self.logged,
                                                chosen_slot=slot_in(prompt) if changes else "")
                if result["duplicate"]:
                    self.receipts.append("计划中已有相同内容，未重复写入。")
                else:
                    prior = {s["id"]: s for s in before["steps"]}
                    for step in result["task"]["steps"]:
                        if prior[step["id"]] != step:
                            note = "" if step.get("reading_ids") and self.logged else (step.get("result") or "")
                            self.receipts.append(f"{step['title']} · {STATES[step['status']]} {note}".strip())
            else:
                result = await app.task_get(arguments)
            task = _task_view(result["task"])
            self.tasks[task["id"]] = result["task"]
            self.task_dates.extend(step["title"][:10] for step in task["steps"])
            return dumps({**result, "task": task})
        if name == "automation_list":
            items = (await app.automation_list({}))["automations"]
            return dumps({"automations": [{
                "title": item["title"], "status": item["status"], "run_at": item["schedule"]["run_at"],
                "task_ids": re.findall(r"\b[0-9a-f]{32}\b", item["prompt"]),
            } for item in items]})
        if name == "automation_create":
            result = await app.plans.schedule(arguments)
            item = result["automation"]
            verb = "已有相同复盘，未重复安排" if result["duplicate"] else "已安排一次本机复盘"
            when = datetime.fromisoformat(item["schedule"]["run_at"].replace("Z", "+00:00")).astimezone(ZoneInfo(app.timezone))
            self.receipts.append(f"{verb}，时间为 {when:%Y-%m-%d %H:%M}（{app.timezone}）。请在到点时保持本机服务运行。")
            return dumps({"duplicate": result["duplicate"], "status": item["status"], "run_at": item["schedule"]["run_at"]})
        raise ValueError("没有这个慢病工具")

    async def _local_figures(self, prompt: str, visit: bool) -> str:
        """Use the queried dates, including every group for a full visit or a multi-metric summary."""
        params = dict(self.windows[-1])
        params = summary_scope(prompt, params)
        data = await self.services.health.summary({**params, "limit": 0}, measures=requested_measures(prompt))
        return visit_sheet(data, self.services.profile) if visit else figures(data, show_missing="日期" in prompt)

    async def review_answer(self, run: dict, content: str | None, *, may_retry: bool) -> tuple[str | None, str | None]:
        prompt = run["user_message"]
        text = (content or "").strip()
        needed = missing_action(run, text, self.successes, intent=intent.get())
        receipts = list(dict.fromkeys(self.receipts))
        if self.denied:
            return "\n".join([*receipts, "你拒绝的操作未执行，本轮不会再次申请。"]), None
        if "health_log" in self.failed and declines_log(prompt) and not receipts:
            return "好的，这次不保存。", None
        if not receipts and (intent.get() == "clarify_unit" or ("health_log" in self.failed and glucose_needs_unit(prompt))):
            if not needed and "mmol" in text.lower() and "mg/" in text.lower() and re.search(r"请问|请确认|[？?]", text):
                return text, None
            return "请确认这次血糖的原始单位是 mmol/L 还是 mg/dL？确认前不会保存。", None
        if self.failed.intersection({"health_log", "health_correct"}) and not self.successes.intersection({"health_log", "health_correct"}):
            return "本次测量未收到成功回执，请在指标记录页核对，没有自动重试。", None
        if engine.get() == "qwen":
            if receipts:
                return "\n".join(receipts), None
            if re.search(r"已.{0,18}(?:保存|记[录入下]|更正|修改|登记|存档|写入)|保存好了|记录好了", text):
                return "本次没有收到写入回执，请核对读数和日期。", None
            if self.windows and not EDIT.search(prompt):
                rows = list(self.loaded_records.values())
                return ("\n".join(reading(r) for r in rows[:10]) if rows else "没有查到符合条件的记录。"), None
            return text or "请补充要登记或查询的读数信息。", None
        if ("task_get" in self.successes and len(self.tasks) == 1 and self.successes <= _READ
                and not self.failed and not self.evidence and not self.windows and needed in (None, "task_update")):
            task = next(iter(self.tasks.values()))
            prior = existing_checkin(prompt, task["steps"], datetime.now(ZoneInfo(self.services.timezone)).date())
            if prior:
                return prior, None
        if needed and needed not in self.failed and not self.rechecked and may_retry:
            self.rechecked = True
            if needed == "查询本机记录":
                return None, "请先实际查询再回答。计划用 task_list 和 task_get，服药登记用 medication_status，测量用 health_summary。"
            if needed == "task_create":
                return None, (
                    "用户本轮给出了具体的周期、动作与时段，要求生成可接受的计划。请调用 task_create 把它交给用户确认。"
                    "计划不代表已发生的测量，不能用 health_log。每一步仅写一个真实日期，不增加测量次数或提醒。"
                )
            if needed == "health_log":
                local = datetime.now(ZoneInfo(self.services.timezone))
                return None, (
                    f"本轮未收到 health_log 的回执。档案时区今天是 {local.date()}。"
                    "请直接解析本人给出的日期、读数、场景和单位，有具体日期即可，不强求具体时分。"
                    "若确为本人真实测量且要求保存，调用 health_log 让本人核对。已存在的同一记录不要再写。"
                )
            return None, (
                f"本轮还没有 {needed} 的成功回执。核对最后一条用户消息，再决定调用工具。"
                "计划打卡先用 task_get 查看实际状态，再传正确的步骤 ID；已有相同记录不得重复写入。"
                "信息不足或用户没有同意则只追问，不要声称完成。只读问题不得修改数据。"
            )
        fallback = False
        if needed == "guideline_search":
            self.evidence = await self.services.search({"query": prompt[:2000]})
            self.citations = self.evidence["results"]
            fallback = True
        elif needed in ("task_get", "health_summary", "查询本机记录"):
            return "这次未能查到可核对的本机记录，请从计划或指标记录页查看。", None
        elif needed and receipts:
            receipts.append("另有操作未收到成功回执，请在对应页面核对。")
        elif needed and needed not in self.successes and not receipts:
            return "尚未收到本机保存成功的回执。请先在对应页面核对记录，避免重复提交。", None
        if self.evidence:
            if not self.evidence["results"]:
                return "\n".join([*receipts, "内置资料里没有找到足以回答这个问题的依据。个人诊疗请向医生核实。"]), None
            if (self.evidence["status"] == "safety_only" or fallback or unsupported_quantity(text, self.evidence["results"])
                    or any(c["id"] in ("bp.potassium", "care.renal") for c in self.evidence["results"])):
                # For treatment decisions and other sensitive questions use only reviewed local wording.
                text = "\n".join([self.evidence["guidance"], *[c["summary"] for c in self.evidence["results"]]])
        if receipts and not self.evidence:
            return "\n".join(receipts), None
        figures = FIGURES_ONLY.search(prompt) or ("没有记录的日期" in prompt and not self.tasks)
        if self.windows and (VISIT.search(prompt) or figures):
            return await self._local_figures(prompt, bool(VISIT.search(prompt))), None
        if (intent.get() != "read" and "task_get" in self.successes and len(self.tasks) == 1 and REVIEW.search(prompt)
                and not self.evidence and not self.windows and "task_create" not in self.successes):
            task = next(iter(self.tasks.values()))
            today = datetime.now(ZoneInfo(self.services.timezone)).date()
            suggest = run.get("source") == "automation" or not re.search(r"只看|只列|先别|仅列|不需要建议", prompt)
            return progress(task, today, suggestion=suggest), None
        if self.citations:
            text = re.split(r"\n(?:#{1,4} )?\**(?:资料来源|资料根据|参考来源|来源链接|参考文献|资料出处)[ 　：:*]", text, maxsplit=1)[0].rstrip()
        text = re.sub(r"\[([^\]]*)\]\(https?://[^)]+\)|https?://[^\s）)]+", r"\1", text)
        year = datetime.now(ZoneInfo(self.services.timezone)).year
        years = {int(d[:4]) for d in self.task_dates if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d)}
        if len(years) == 1:
            year = years.pop()
        return "\n".join([*receipts, align_weekdays(text, year)]) + source_links(self.citations), None

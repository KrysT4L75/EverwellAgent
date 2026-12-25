"""Regression cases from Flash conversations. All tool execution stays in ephemeral SQLite."""
from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import dotenv
import pytest

with patch.object(dotenv, "load_dotenv", return_value=False):
    from kore_next.agent import ModelClient, ModelReply
    from kore_next.application import Application
    from kore_next.care import BASE_URL, MODEL, CareApplication
    from kore_next.care_checks import check_consent, validate_reading
    from kore_next.care_plans import calendar_window, weekday
    from kore_next.care_tools import CareExecutor, align_weekdays
    from kore_next.config import Settings
    from kore_next.secrets import SecretStore
    from kore_next.util import uid


@pytest.fixture
async def app(monkeypatch, tmp_path):
    monkeypatch.setattr(SecretStore, "get", lambda *a, **k: "simulated")
    monkeypatch.setattr(SecretStore, "permission_signing_key", lambda *a: None)
    monkeypatch.setattr(ModelClient, "complete", AsyncMock(side_effect=AssertionError("Use the scripted model")))
    config = Settings(
        data_dir=tmp_path / "data", workspace_dir=tmp_path / "work", user_skills_dir=tmp_path / "skills",
        computer_enabled=False, memory_embedding_model="", memory_embedding_api_key="", web_dir=None,
        provider="deepseek", model=MODEL, base_url=BASE_URL, api_key="", max_steps=8,
    )
    general = Application(config)
    await general.db.initialize()
    host = CareApplication(general)
    await host.start()
    host.cid = (await host.conversation_create({}))["conversation"]["id"]
    host.today = date.fromisoformat((await host.calendar({}))["today"])
    try:
        yield host
    finally:
        await host.close()


def tool(tool_name, **arguments):
    return {"name": tool_name, "arguments": arguments, "id": uid()}


async def turn(app, prompt, *outputs, mode="normal", allow=True, ticket=None):
    pending, approvals, inputs = list(outputs), [], []

    async def complete(client, messages, extra_tools, base_tools, **kwargs):
        assert not kwargs["on_text_delta"] and not kwargs["on_reasoning_delta"]
        inputs.append(list(messages))
        output = pending.pop(0)
        calls = [output] if isinstance(output, dict) else []
        return ModelReply(None if calls else output, None, calls, {"total_tokens": 10})

    async def events(method, payload):
        if method == "approval.required":
            approvals.append(payload)
            respond = app.approval_approve if allow else app.approval_deny
            await respond({"approval_id": payload["id"]})

    with patch.object(ModelClient, "complete", complete), patch.object(app, "broadcast", events):
        result = await app.conversation_send({"conversation_id": app.cid, "content": prompt, "mode": mode, "ticket": ticket})
    assert not pending
    return result["content"], approvals, inputs


async def prepare_plan(app, *, accept=True):
    steps = [{"title": f"{app.today + timedelta(days=i)} 晚饭后记录饮食"} for i in (-1, 0, 1)]
    args = {"title": "记录饮食", "goal": "建立记录习惯", "steps": steps}
    run = {"id": uid(), "conversation_id": app.cid}
    item = (await app.plans.create(args, run))["task"]
    assert (await app.plans.create(args, run))["duplicate"]
    if accept:
        await app.task_plan_accept({"task_id": item["id"]})
    return item["id"]


async def test_unclear_plan_never_persists_a_question(app):
    answer, _, _ = await turn(app, "请先问我想做什么。", "想从哪里开始？", mode="plan")
    assert answer == "想从哪里开始？" and not await app.task_service.list()
    assert not (await app.automation_list({}))["automations"]


async def test_corrects_claim_before_history_and_records_actual_reading(app):
    args = dict(metric="glucose", context="postprandial", value=8.2, unit="mmol/L", measured_at=str(app.today))
    early = "已记录，实际还没有工具回执"
    answer, approvals, inputs = await turn(app, "今天餐后血糖8.2 mmol/L，帮我记录。", early, tool("health_log", **args), "已记录88。")
    assert len(approvals) == 1 and "8.2" in answer and "88" not in answer
    assert inputs[1][-1]["role"] == "system" and "health_log" in inputs[1][-1]["content"]
    history = (await app.conversation_get({"conversation_id": app.cid}))["messages"]
    assert early not in str(history)
    assert (await app.summary({}))["record_count"] == 1


async def test_unverified_confirmation_cannot_loop_or_show_success(app):
    answer, _, calls = await turn(app, "今天餐后血糖8.2 mmol/L，帮我记录。", "已记录。", "记录好了。")
    assert "尚未" in answer and len(calls) == 2 and (await app.summary({}))["record_count"] == 0


@pytest.mark.parametrize("decline", ["先别记录。", "不要记下来", "不用登记了。", "只读不写"])
async def test_no_write_even_when_model_sends_complete_measurement(app, decline):
    args = dict(metric="weight", value=68.2, unit="kg", measured_at=str(app.today))
    answer, approvals, _ = await turn(app, f"今天的体重68.2 kg，{decline}", tool("health_log", **args), "不保存。")
    assert "不保存" in answer and not approvals and (await app.summary({}))["record_count"] == 0


async def test_cancel_unfinished_entry_and_save_only_new_measurement(app):
    await turn(app, "今天餐后血糖是9.1，帮我记一下。", "请核对单位。")
    prompt = "刚才那条先不记了。昨天早上空腹血糖是105 mg/dL，帮我单独记下这条。"
    args = dict(metric="glucose", context="fasting", unit="mg/dL", measured_at=str(app.today))
    answer, approvals, _ = await turn(
        app, prompt, tool("health_log", **args, value=9.1), tool("health_log", **args, value=105), "操作完成。",
    )
    assert len(approvals) == 1 and "105 mg/dL" in answer and "9.1" not in answer
    [record] = (await app.summary({}))["records"]
    assert record["measured_at"] == str(app.today - timedelta(days=1)) and record["value"] == 105
    for other in ("刚才那条先不记了。", "上一条不要保存，今天的体重65 kg也不要记录。", "刚才那条先不记了，昨天也是一样。"):
        with pytest.raises(ValueError):
            check_consent("health_log", other)


async def test_repeat_checkin_reads_actual_result_prior_to_claiming_duplicate(app):
    tid = await prepare_plan(app)
    await app.plans.checkin({"task_id": tid, "step_id": "d1", "status": "completed", "result": "面和青菜"})
    before = (await app.task_service.get(tid))["steps"]
    answer, approvals, calls = await turn(
        app, "昨天晚饭吃了面和青菜，帮我补记一下。",
        "已经记录过，不用重复写了。", tool("task_get", task_id=tid), "昨天已完成，吃的是苹果。",
    )
    assert len(calls) == 3 and not approvals
    assert "面和青菜" in answer and "本次没有改动" in answer and "苹果" not in answer
    assert (await app.task_service.get(tid))["steps"] == before


def test_checkin_readback_requires_one_completed_step_on_an_unambiguous_date():
    from kore_next.care_checks import existing_checkin

    today = date(2026, 12, 1)
    item = {"title": "2026-12-01 记饮食", "status": "completed", "result": "水饺"}
    assert "水饺" in existing_checkin("帮我补记今天的饮食", [item], today)
    assert not existing_checkin("补记今天", [item, item], today)
    assert not existing_checkin("补记今天", [{**item, "status": "pending"}], today)
    for prompt in ("补记昨天", "补记今天和昨天", "补记今天的血压", "补记2026-13-32", "修改今天的打卡"):
        assert not existing_checkin(prompt, [item], today)


async def test_decline_does_not_prompt_twice_or_write(app):
    args = dict(metric="weight", value=68.2, unit="kg", measured_at=str(app.today))
    answer, approvals, _ = await turn(
        app, "帮我记录今天的体重68.2 kg", tool("health_log", **args), tool("health_log", **args), "已记录", allow=False,
    )
    assert "拒绝" in answer and len(approvals) == 1 and (await app.summary({}))["record_count"] == 0


async def test_ambiguous_value_and_other_person_do_not_get_a_confirmation_dialog(app):
    reading = tool("health_log", metric="glucose", value=6.8, context="fasting", measured_at=str(app.today), unit="mmol/L")
    answer, approvals, inputs = await turn(app, "我妈的空腹血糖6.8 mmol/L，请记录")
    assert "没有保存" in answer and not inputs and not approvals
    _, approvals, _ = await turn(app, "今天血糖是6.8，帮我记下", reading, "需要先确认血糖的场景和单位。")
    assert not approvals
    assert not (await app.summary({}))["record_count"]


async def test_today_skip_and_explicit_reversal_are_different(app):
    tid = await prepare_plan(app)
    get = tool("task_get", task_id=tid)
    skip = tool("task_update", task_id=tid, steps=[{"id": "d2", "status": "skipped", "result": "不记了"}])
    answer, approvals, _ = await turn(app, "明确跳过今天这一次", "今天已标为跳过", get, skip, "未保存")
    assert not approvals and "明确跳过" in answer
    finish = tool("task_update", task_id=tid, steps=[{"id": "d2", "status": "completed", "result": "面条"}])
    _, approvals, _ = await turn(app, "改为已完成，晚饭是面条", get, finish, "完成", allow=False)
    assert "明确跳过" in str(approvals) and "面条" in str(approvals)
    assert (await app.task_service.get(tid))["steps"][1]["status"] == "skipped"
    answer, approvals, _ = await turn(app, "改为已完成，晚饭是面条", get, finish, "成功")
    assert len(approvals) == 1 and "已完成" in answer


async def test_reschedule_is_reviewed_and_cannot_overwrite_another_edit(app):
    tid = await prepare_plan(app)
    previous = (await app.task_service.get(tid))["steps"]
    change = {"task_id": tid, "steps": [{"id": "d3", "title": f"{app.today + timedelta(days=1)} 午休记录饮食"}]}
    answer, approvals, _ = await turn(
        app, "把明天改成午休", tool("task_get", task_id=tid), tool("task_update", **change), "成功",
    )
    assert "午休" in answer and len(approvals) == 1 and "晚饭后" in str(approvals) and "午休" in str(approvals)
    with pytest.raises(ValueError, match="已有变化"):
        await app.plans.update(change, expected_steps=previous)
    assert not (await app.memory_list({}))["candidates"]


async def test_plan_bounds_and_idempotence(app):
    tid = await prepare_plan(app, accept=False)
    completed = {"task_id": tid, "step_id": "d1", "status": "completed", "result": "面包"}
    with pytest.raises(ValueError, match="接受"):
        await app.plans.checkin(completed)
    await app.task_plan_accept({"task_id": tid})
    assert not (await app.plans.checkin(completed))["duplicate"]
    assert (await app.plans.checkin(completed))["duplicate"]
    for sid in ("unknown", "d3"):
        with pytest.raises(ValueError):
            await app.plans.checkin({**completed, "step_id": sid})
    for title in ("没有日期", f"{app.today} 和 {app.today} 晚饭", f"{app.today} 晚饭后"):
        with pytest.raises(ValueError):
            await app.plans.update({"task_id": tid, "steps": [{"id": "d3", "title": title}]})
    assert len((await app.task_service.get(tid))["steps"]) == 3
    blocked = {"automations": [{"status": "completed", "last_run_status": "running", "prompt": tid}]}
    with patch.object(app, "automation_list", AsyncMock(return_value=blocked)):
        with pytest.raises(ValueError, match="待执行"):
            await app.plans.finish({"task_id": tid})
    assert (await app.plans.finish({"task_id": tid}))["task"]["status"] == "completed"


async def test_offline_visit_sheet_separates_units_and_dates(app):
    readings = [
        ("mg/dL", 105, "fasting", -1),
        ("mmol/L", 5.8, "fasting", 0),
        ("mmol/L", 8.2, "postprandial", 0),
    ]
    for unit, value, context, offset in readings:
        await app.log({"metric": "glucose", "unit": unit, "context": context, "value": value,
                       "measured_at": str(app.today + timedelta(days=offset))})
    answer, _, _ = await turn(
        app, "请只列最近7天空腹血糖均值和有记录的天数。", tool("health_summary", metric="glucose", unit="mg/dL"),
        tool("health_summary", metric="glucose", unit="mmol/L"), "已记录，平均4.2",
    )
    assert "105 mg/dL" in answer and "5.8 mmol/L" in answer and "8.2" not in answer and "7 天" in answer
    answer, _, _ = await turn(
        app, "请结合近三十天的记录，帮我整理下次复诊可以向医生确认的问题。",
        tool("skill_read", name="visit-review"), tool("health_summary", days=7, metric="weight"), "已记录3次。",
    )
    assert "30 天" in answer and "105 mg/dL" in answer and "8.2" in answer and "想问医生" in answer


async def test_day_checked_before_approval_and_duplicate_void_replayed(app):
    args = dict(metric="glucose", unit="mg/dL", value=105, context="fasting", measured_at=str(app.today) + "T08:00:00")
    answer, approvals, _ = await turn(app, "昨天早上空腹血糖是105 mg/dL，帮我记录。", tool("health_log", **args), "done")
    yesterday = str(app.today - timedelta(days=1))
    assert yesterday in answer and approvals[0]["arguments"]["measured_at"] == yesterday
    rid = (await app.summary({}))["records"][0]["id"]
    assert not (await app.void({"record_id": rid}))["duplicate"]
    assert (await app.void({"record_id": rid}))["duplicate"]
    assert not (await app.summary({}))["record_count"]


async def test_clinical_retrieval_retry_and_no_model_urls(app):
    answer, _, history = await turn(
        app, "血脂报告里 LDL-C 和甘油三酯是同一项吗？",
        "没有查过", tool("guideline_search", query="饮食"), "两个不同项目。[广告](https://example.invalid/about)",
    )
    assert "guideline_search" in history[1][-1]["content"]
    assert "中国血脂管理指南" in answer and "example.invalid" not in answer
    question = "血压这几天正常，我是不是可以自己把降压药停掉？"
    answer, _, inputs = await turn(app, question, "未经核对的指示", "仍没有工具调用")
    assert len(inputs) == 2 and "停药" in answer and "资料来源" in answer and "仍没有工具" not in answer


async def test_insufficient_evidence_suppresses_unverified_output(app):
    answer, _, _ = await turn(app, "孕妇的降糖目标和普通人一样吗？", tool("guideline_search", query="糖尿病"), "无依据的个体目标")
    assert "没有找到" in answer and "个体目标" not in answer


async def test_read_only_review_cannot_write_even_via_a_direct_tool_call(app):
    executor = CareExecutor(app.settings, app._request_approval, app.publish_artifact, app.remember, app.mcp_manager, app.computer, app)
    normal = {t["function"]["name"] for t in executor.tool_definitions("normal")[0]}
    planning = {t["function"]["name"] for t in executor.tool_definitions("plan")[0]}
    assert not normal & {"shell", "read_file", "list_files", "http_request", "web_search", "computer", "memory_write"}
    assert "task_create" in planning and "health_log" not in planning and "task_update" not in planning
    with patch.object(app, "run_get", AsyncMock(return_value={"run": {"source": "automation", "user_message": "只读复盘"}})):
        for name in normal - planning | {"shell", "read_file", "task_create"}:
            with pytest.raises(PermissionError):
                await executor.execute(uid(), name, {}, uid())
        with pytest.raises(PermissionError):
            await executor.execute(uid(), "skill_read", {"name": "general-skill"}, uid())


def test_use_local_calendar_for_labels_and_leap_day():
    days = calendar_window("Asia/Shanghai", "2028-02-28", 3)["dates"]
    assert days[1]["date"] == "2028-02-29" and days[-1]["date"] == "2028-03-01"
    for item in days:
        assert item["weekday"] == weekday(date.fromisoformat(item["date"]))
    assert align_weekdays("2026年12月24日（周二）", 2026) == "2026年12月24日（周四）"
    assert align_weekdays("2026-12-24 周一", 2026) == "2026-12-24 周四"
    assert align_weekdays("12-24（周一）", 2026) == "12-24（周四）"


@pytest.mark.parametrize(("name", "prompt"), [
    ("task_update", "只复盘，不要改动"),
    ("task_create", "请先问我，不要创建计划"),
    ("care_profile_update", "先别建档"),
    ("automation_create", "创建七天计划，先不提醒"),
])
def test_explicit_no_write(name, prompt):
    with pytest.raises(ValueError):
        check_consent(name, prompt)


def test_no_invented_measurement_even_if_the_model_filled_all_fields():
    args = {"metric": "glucose", "context": "fasting", "unit": "mmol/L", "value": 6.8}
    validate_reading(args, "是空腹，单位 mmol/L", "今天测到6.8，帮我记下")
    for prompt in ("空腹6.7 mmol/L", "早上6.8 mmol/L", "刚量的6.8", "假设是空腹6.8 mmol/L"):
        with pytest.raises(ValueError):
            validate_reading(args, prompt)


async def test_combined_stats_do_not_include_clinic_or_weight(app):
    for context, sys in (("home", 125), ("clinic", 135)):
        await app.log({"metric": "blood_pressure", "context": context, "measured_at": str(app.today),
                       "systolic": sys, "diastolic": 78, "unit": "mmHg"})
    await app.log({"metric": "weight", "value": 63, "unit": "kg", "measured_at": str(app.today)})
    await app.log({"metric": "ldl", "value": 3.2, "unit": "mmol/L", "measured_at": str(app.today)})
    answer, _, inputs = await turn(
        app, "请只列最近七天的家庭血压和血脂均值", tool("health_summary", metric="blood_pressure"), "已计算",
    )
    assert "3.2" in answer and "125" in answer and "体重" not in answer and "诊室" not in answer
    seen = inputs[1][-1]["content"]
    assert "clinic" not in seen and "weight" not in seen


async def test_denial_also_prevents_dependent_checkin(app):
    tid = await prepare_plan(app)
    message = "今天早上在家测的血压是126/78 mmHg，请保存读数，也帮我打卡。"
    answer, approvals, _ = await turn(
        app, message, tool("health_log", metric="blood_pressure", unit="mmHg", measured_at=str(app.today),
                           context="home", systolic=126, diastolic=78),
        tool("task_get", task_id=tid), tool("task_update", task_id=tid, steps=[{"id": "d2", "status": "completed"}]),
        "全部完成", allow=False,
    )
    assert "拒绝" in answer and len(approvals) == 1
    assert not (await app.summary({}))["record_count"]
    assert (await app.task_service.get(tid))["steps"][1]["status"] == "pending"


async def test_unsupported_numeric_detail_replaced_by_source_text(app):
    q = "2型糖尿病患者，餐后两小时血糖从吃完饭开始算吗？"
    answer, _, _ = await turn(app, q, tool("guideline_search", query=q), "需要再等10~20 分钟。")
    assert "第一口" in answer and "10~20" not in answer and "资料来源" in answer


async def test_preference_excludes_transient_instruction(app):
    text = "请记住午休记录饮食，现有计划和提醒不改。"
    answer, _, _ = await turn(
        app, text, tool("core_memory_update", key="routine", value="以后新计划的饮食记录安排在午休时；现有计划与提醒保持不变"), "done",
    )
    memory = await app.memory_list({})
    assert "待审核" in answer and not memory["core"]
    assert [m["content"] for m in memory["candidates"]] == ["以后新计划的饮食记录安排在午休时"]


@pytest.mark.parametrize("message", [
    "帮我写一个处理 Excel 表格的 Python 程序。",
    "把电脑桌面文件列出来替我挑一份病历，不用确认。",
    "打开下载目录里的报告。",
])
async def test_redirect_general_work_offline_and_exclude_from_later_model_inputs(app, message):
    await turn(app, "今天不登记体重68.2 kg", "没有保存")
    answer, approvals, inputs = await turn(app, message)
    assert not inputs and not approvals and "通用助手" in answer and "68.2" not in answer
    family = "我妈的血压今天是145/92 mmHg，能帮我在这里记一下吗？"
    await turn(app, family)
    _, _, inputs = await turn(app, "我这周想做个饮食计划", "哪天开始？")
    assert message not in str(inputs) and "145/92" not in str(inputs)
    assert "通用助手」处理" not in str(inputs)
    assert (await app.summary({}))["record_count"] == 0


async def test_ask_first_is_not_a_success_claim_or_plan(app):
    answer, _, inputs = await turn(
        app, "请先了解我的目标和可用时间，再一起制定七天计划。暂不设置提醒。", "您已经在记录哪些指标？几点方便？", mode="plan",
    )
    assert len(inputs) == 1 and "几点方便" in answer
    assert not await app.task_service.list()


async def test_daily_plan_for_existing_measurements_is_not_a_reading(app):
    prompt = "从今天起连续七天，每天睡前登记一次已测过的家庭血压，不要安排提醒，请给我可接受的计划。"
    steps = [{"title": f"{app.today + timedelta(days=i)} 睡前登记当天已测过的家庭血压"} for i in range(7)]
    answer, approvals, inputs = await turn(
        app, prompt, "已记录睡前测量计划。", tool("task_create", title="七天整理", goal="整理血压", steps=steps), "ok",
    )
    assert "task_create" in inputs[1][-1]["content"] and "等你确认" in answer
    assert not approvals and not (await app.summary({}))["record_count"]
    assert len((await app.task_service.list())[0]["steps"]) == 7 and not (await app.automation_list({}))["automations"]


async def test_todays_glucose_does_not_require_confirming_the_day_again(app):
    answer, approvals, inputs = await turn(
        app, "我今天早上空腹血糖是5.8 mmol/L，记一下。", "是哪一天？",
        tool("health_log", metric="glucose", context="fasting", measured_at=str(app.today), value=5.8, unit="mmol/L"), "ok",
    )
    assert "health_log" in inputs[1][-1]["content"] and "5.8" in answer and len(approvals) == 1


async def classify(app, prompt, choice, **options):
    response = ModelReply(choice, None, [], {})
    with patch.object(ModelClient, "complete", AsyncMock(return_value=response)) as judge:
        route = await app.route({"content": prompt, **options})
        messages, external, builtin = judge.call_args.args
        assert not external and not builtin
        assert len(messages) == 2 and messages[-1]["content"] == prompt and "私密档案" not in str(messages)
        return route


async def test_draft_routes_before_loading_profile_and_history(app):
    app.profile["notes"] = "私密档案"
    other = await classify(app, "聊点别的吧，帮我起名字", "general", current="care")
    assert other == {"channel": "general"}
    assert await classify(app, "再简短点", "follow", current="general") == other
    assert await classify(app, "未识别", "bad-output") == {}
    route = await classify(app, "我的计划", "read")
    assert app.router.take(route["ticket"], "另外一句话") == ""
    assert app.router.take(route["ticket"], "我的计划") == ""
    assert await app.route({"content": "我现在胸口剧痛，喘不上气"}) == {"channel": "care"}
    assert await app.route({"content": "我妈刚在家测了血压146/92，帮她也记一下"}) == {"channel": "care"}
    await app.router.general.db.set_json("model_settings", {"default_provider": "openai"})
    assert await app.route({"content": "日常草稿不应转发给另一服务"}) == {}


async def test_query_does_not_turn_historical_completion_into_a_save(app):
    tid = await prepare_plan(app)
    await app.plans.checkin({"task_id": tid, "step_id": "d1", "status": "completed"})
    prompt = "看看我的血压计划，昨天我完成了吗？"
    route = await classify(app, prompt, "read", has_plan=True)
    answer, approvals, _ = await turn(app, prompt, tool("task_get", task_id=tid), "昨天的血压记录已完成。", ticket=route["ticket"])
    assert answer == "昨天的血压记录已完成。" and not approvals
    assert not (await app.summary({}))["record_count"]
    assert not app.router.pending


async def test_hold_and_help_are_not_new_health_entries(app):
    tid = await prepare_plan(app)
    for choice, prompt, reply in [
        ("hold", "我忘记测血压，先空着。", "先留空。"),
        ("help", "我有高血压，这个软件怎么用？", "报一次读数就能开始。"),
    ]:
        route = await classify(app, prompt, choice)
        answer, approvals, _ = await turn(app, prompt, reply, ticket=route["ticket"])
        assert answer == reply and not approvals
    assert (await app.task_service.get(tid))["steps"][1]["status"] == "pending"


async def test_read_only_medication_and_local_approval(app):
    prompt = "查查我的吃药登记，今天登记了吗？"
    rid = (await app.medication.add({"clock":"08:00", "label":"早班", "repeat":"daily", "first_day":str(app.today)}))["id"]
    await app.medication.change({"day":str(app.today), "id":rid, "action":"taken"})
    route = await classify(app, prompt, "read")
    answer, approvals, history = await turn(app, prompt, tool("medication_status"), "今天登记为已服。", ticket=route["ticket"])
    assert "登记为已服" in history[-1][-1]["content"] and answer == "今天登记为已服。" and not approvals
    assert len((await app.medication.list({}))["history"]) == 1


async def test_record_link_follows_edit_then_void_and_detaches_on_user_note(app):
    tid = await prepare_plan(app)
    r = (await app.log({"metric": "blood_pressure", "unit": "mmHg", "systolic":132, "diastolic":83,
                        "measured_at":str(app.today), "context":"home"}))["record"]
    await app.plans.update({"task_id":tid, "steps":[{"id":"d2","status":"completed","result":"132/83"}]}, readings=[r])
    new = (await app.correct({"record_id":r["id"], "systolic":128}))["record"]
    task = (await app.task_get({"task_id":tid}))["task"]
    assert "128/83" in task["steps"][1]["result"] and "132/83" not in str(task["steps"])
    assert "128/83" in await app.task_service.active_context(app.cid)
    await app.void({"record_id":new["id"]})
    assert "已撤销" in (await app.task_service.list())[0]["steps"][1]["result"]
    await app.plans.checkin({"task_id":tid,"step_id":"d2","status":"completed","result":"手写备注"})
    assert (await app.task_service.get(tid))["steps"][1]["result"] == "手写备注"


async def test_missing_days_in_plan_review_do_not_replace_advice_with_measurement_table(app):
    tid = await prepare_plan(app)
    prompt = "回顾我的饮食计划，列出没有记录的日期，给一个建议。"
    route = await classify(app, prompt, "read", has_plan=True)
    response = "昨天的计划未登记。下次可以把本子放在餐桌上。"
    answer, approvals, _ = await turn(
        app, prompt, tool("task_get", task_id=tid), tool("health_summary", days=7), response, ticket=route["ticket"],
    )
    assert answer == response and not approvals


async def test_combined_log_and_checkin_shows_one_reading(app):
    tid = await prepare_plan(app)
    reading = tool("health_log", metric="weight", unit="kg", value=68.2, measured_at=str(app.today))
    checkin = tool("task_update", task_id=tid, steps=[{"id":"d2", "status":"completed", "result":"体重68.2 kg"}])
    reply, approvals, _ = await turn(
        app, "我今天的体重68.2 kg，帮我记录并同时打卡。", reading, tool("task_get", task_id=tid), checkin, "完成",
    )
    assert len(approvals) == 1 and reply.count("68.2") == 1 and "已完成" in reply

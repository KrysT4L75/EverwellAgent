"""Synthetic application turns, no GPU, outside service or provider credentials."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from test_care_behavior import app as app
from test_care_behavior import tool, turn

from everwell.agent import ModelClient, ModelReply
from everwell.application import RpcFault
from everwell.care_checks import check_consent
from everwell.care_local import LOCAL_MODEL, LOCAL_TOOLS, LocalInferenceError, engine, parse_action


def answer(text):
    return {"text": text, "input_tokens": 72, "output_tokens": 9}


def xml(name, **args):
    fields = "".join(f"<parameter={k}>\n{v}\n</parameter>\n" for k, v in args.items())
    return f"<tool_call>\n<function={name}>\n{fields}</function>\n</tool_call>"


async def send(app, content, model="qwen"):
    return await app.conversation_send({"conversation_id": app.cid, "content": content, "engine": model})


@pytest.fixture
def worker(app, monkeypatch):
    monkeypatch.setattr("everwell.care.paths", lambda: ("test", "test"))
    mock = AsyncMock()
    monkeypatch.setattr(app.local_worker, "infer", mock)
    return mock


@pytest.mark.parametrize("raw", [
    "", "<tool_call>", "<think>not an action</think>", xml("task_create"), xml("health_log", value=3),
    xml("health_summary", days=True), xml("health_summary", unknown="value"),
    xml("health_summary") * 2, xml("health_summary", days="NaN"), xml("health_summary") + "done",
    xml("health_summary", days=1).replace("</function>", "<parameter=days>2</parameter></function>"),
])
def test_native_xml_is_one_closed_allowed_action(raw):
    with pytest.raises(ValueError):
        parse_action(raw, set(LOCAL_TOOLS))


@pytest.mark.parametrize("suffix", ["暂时不登记。", "不要存进系统。", "这次不登记。", "不同意把这条数据写入。", "先别帮我存档。"])
def test_explicit_veto_before_approval(suffix):
    with pytest.raises(ValueError):
        check_consent("health_log", "今天我体重 62 kg，" + suffix)
    check_consent("health_log", "今天我体重 62 kg，帮我记下来。")


async def test_no_cloud_route_or_context_leak_and_correct_turn_provenance(app, worker):
    worker.return_value = answer("这次血糖的原始单位是 mmol/L 还是 mg/dL？")
    text = "我昨天测到空腹血糖6.1，帮我记一下。"
    assert await app.route({"content": text, "engine": "hybrid"}) == {"channel": "care"}
    assert await app.route({"content": "请聊聊", "engine": "qwen"}) == {"channel": "care"}
    result = await send(app, text, "hybrid")
    assert "单位" in result["content"]
    await asyncio.gather(*list(app.background_tasks))
    assert engine.get() == ""
    ModelClient.complete.assert_not_awaited()
    messages, tools = worker.await_args.args
    assert [m["role"] for m in messages] == ["system", "user"]
    assert {t["function"]["name"] for t in tools} == LOCAL_TOOLS
    events = (await app.trace_get({"run_id": result["run"]["id"]}))["events"]
    assert any(e["type"] == "model_response" or e["type"] == "assistant_message" for e in events)
    assert all(e["model"] == LOCAL_MODEL for e in events)
    _, _, cloud = await turn(app, "你好", "你好")
    assert "6.1" not in str(cloud)
    rows = (await app.conversation_get({"conversation_id": app.cid}))["messages"]
    assert [m["name"] for m in rows if m["role"] == "assistant"] == ["care_qwen", "care_deepseek"]


@pytest.mark.parametrize(("approve", "unit"), [(True, "mmol/L"), (True, "单位是 mmol/L。"), (False, "单位是 mmol/L。")])
async def test_local_followup_requires_one_real_approval_and_uses_receipt(app, worker, approve, unit):
    worker.side_effect = [
        answer("这次血糖的原始单位是 mmol/L 还是 mg/dL？"),
        answer(xml("health_log", metric="glucose", measured_at=str(app.today), unit="mmol/L", context="fasting", value=6.1)),
    ]
    approvals = []

    async def on_event(method, item):
        if method == "approval.required":
            approvals.append(item["tool_name"])
            await (app.approval_approve if approve else app.approval_deny)({"approval_id": item["id"]})

    with patch.object(app, "broadcast", on_event):
        await send(app, "我昨天测到空腹血糖6.1，请帮我记一下。")
        result = await send(app, unit)
    assert approvals == ["health_log"]
    assert worker.await_count == 2
    data = await app.summary({})
    if approve:
        assert "已记录" in result["content"] and "6.1" in result["content"]
        assert data["record_count"] == 1 and data["records"][0]["measured_at"] == str(app.today - timedelta(days=1))
    else:
        assert "拒绝" in result["content"] and not data["record_count"]


async def test_local_unavailable_never_retries_in_cloud(app, monkeypatch):
    monkeypatch.setattr("everwell.care.paths", lambda: None)
    with pytest.raises(RpcFault):
        await send(app, "帮我记下今天体重 62 kg")
    ModelClient.complete.assert_not_awaited()
    assert not (await app.conversation_get({"conversation_id": app.cid}))["messages"]


async def test_no_unsupported_intent_or_false_success(app, worker):
    worker.return_value = answer("好的，本次测量已保存。")
    assert "回执" in (await send(app, "今天体重62 kg，帮我记下。"))["content"]
    assert "DeepSeek" in (await send(app, "请帮我制定本周计划"))["content"]
    assert worker.await_count == 1 and not (await app.summary({}))["record_count"]
    ModelClient.complete.assert_not_awaited()


async def test_hybrid_keeps_plan_in_api_and_care_rules_local(app, worker):
    cloud = AsyncMock(return_value=ModelReply("你希望安排几天？", None, [], {"total_tokens": 1}))
    with patch.object(ModelClient, "complete", cloud):
        await send(app, "我想讨论一下计划", "hybrid")
        local = await send(app, "请记住，以后回答简短一点。", "qwen")
        assert "已记住" in local["content"]
        cloud.assert_awaited_once()
    worker.assert_not_awaited()


async def test_failed_correction_cannot_claim_success_from_model_prose(app):
    text, approvals, _ = await turn(app, "是19点那条", tool("health_correct", record_id="stale", value=62.5),
                                    "已将体重更正为 62.5 kg。")
    assert not approvals and "未收到成功回执" in text and "已将" not in text


async def test_worker_error_never_falls_back_to_paid_api(app, worker):
    worker.side_effect = LocalInferenceError("本机显存不足。")
    with pytest.raises(RpcFault, match="本机显存不足。.*没有改用云端"):
        await send(app, "帮我记下今天体重62kg", "hybrid")
    assert not (await app.summary({}))["record_count"]
    ModelClient.complete.assert_not_awaited()
    assert engine.get() == ""


async def test_api_asks_for_missing_unit_without_offering_writes(app, worker):
    prompt = "我昨天测到空腹血糖6.1，帮我记一下。"
    text = "请问这个数值的单位是 mmol/L 还是 mg/dL？"
    cloud = AsyncMock(return_value=ModelReply(text, None, [], {"total_tokens": 2}))
    with patch.object(ModelClient, "complete", cloud):
        assert await app.route({"content": prompt, "care_only": True, "engine": "deepseek"}) == {"channel": "care"}
        reply = await send(app, prompt, "deepseek")
    cloud.assert_awaited_once()
    assert cloud.await_args.args[1:] == ([], [])
    assert reply["content"] == text and not (await app.summary({}))["record_count"]
    worker.assert_not_awaited()


@pytest.mark.parametrize("many", [True, False])
async def test_single_row_limit_does_not_hide_ambiguous_corrections(app, worker, many):
    day = str(app.today - timedelta(days=1))
    row = await app.log({"metric": "weight", "unit": "kg", "measured_at": day + "T08:00:00", "value": 62.5})
    if many:
        await app.log({"metric": "weight", "unit": "kg", "measured_at": day + "T19:00:00", "value": 63.0})
    worker.side_effect = [
        answer(xml("health_summary", metric="weight", start_date=day, end_date=day, limit=1)),
        answer(xml("health_correct", record_id=row["record"]["id"], value=62.7)),
    ]
    approvals = []

    async def on_event(method, item):
        if method == "approval.required":
            approvals.append(item["tool_name"])
            await app.approval_approve({"approval_id": item["id"]})

    with patch.object(app, "broadcast", on_event):
        receipt = (await send(app, "昨天的体重记错了，请更正为62.7 kg。"))["content"]
    records = (await app.summary({}))["records"]
    if many:
        assert "唯一" in receipt and not approvals and worker.await_count == 1
        assert {r["value"] for r in records} == {62.5, 63.0}
    else:
        assert "已更正" in receipt and approvals == ["health_correct"]
        assert len(records) == 1 and records[0]["value"] == 62.7


@pytest.mark.parametrize("text", [
    "今天我的体重是62斤，请帮我记一下。", "今天和昨天我体重都是62 kg，帮我记一下。", "今天我的血糖是62 mg/dL，帮我记一下。",
])
async def test_local_never_converts_units_or_invents_a_metric_or_date(app, worker, text):
    worker.return_value = answer(xml("health_log", metric="weight", measured_at=str(app.today), unit="kg", value=62))

    async def reject_unexpected(method, item):
        if method == "approval.required":
            await app.approval_deny({"approval_id": item["id"]})

    with patch.object(app, "broadcast", reject_unexpected):
        result = await send(app, text)
    assert "未收到成功回执" in result["content"] and not (await app.summary({}))["record_count"]

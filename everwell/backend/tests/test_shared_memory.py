"""Fictitious data only. No provider, system vault, user profile or model files needed."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import pytest
import test_application
from test_care_behavior import app as app
from test_care_behavior import tool, turn
from test_care_memory import decision, move, new_plan, offer

from everwell.agent import ModelClient, ModelReply
from everwell.care_local import engine
from everwell.care_route import intent
from everwell.config import Settings
from everwell.database import Database
from everwell.memory import MemoryService
from everwell.memory_models import BGEReranker, configured_reranker
from everwell.memory_search import MemorySearch
from everwell.util import dumps

general = test_application.app


async def enabled(service, text, **fields):
    note = await service.create(title=text, summary=text, content=fields.pop("content", text), **fields)
    return await service.confirm(note["id"], note["revision"])


@pytest.fixture
async def pair(tmp_path):
    shared = Database(tmp_path / "catalog.sqlite")
    result = []
    for tag in ("General", "ChronicalCare"):
        db = Database(tmp_path / tag / "owner.db")
        await db.initialize()
        service = MemoryService(db, catalog=shared, workspace=tag)
        await service.initialize()
        result.append(service)
    return result


class Encoder:
    local = True
    model_name = "offline-test"
    min_similarity = 0.55

    def __init__(self):
        self.sent = []

    async def embed_documents(self, texts):
        self.sent.extend(texts)
        return [[1, 0] if "折线图" in t else [0, 1] for t in texts]

    async def embed_query(self, text):
        return [1, 0]


class Ranker:
    def __init__(self, result=None):
        self.calls = []
        self.result = result

    async def score(self, query, documents):
        self.calls.append((query, list(documents)))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result if self.result is not None else [0.9] * len(documents)


async def test_tags_protect_queries_management_rebuild_and_settings(pair):
    a, b = pair
    left = await enabled(a, "通用折线图")
    right = await enabled(b, "健康折线图")
    pending = await b.create(title="待确认", summary="折线图", content="折线图")
    assert a.catalog.path == b.catalog.path and a.db.path != b.db.path
    assert a.store.directory != b.store.directory
    assert not (await a.catalog.fetchone("SELECT 1 FROM sqlite_master WHERE name='runs'"))
    for op in (a.get(left["id"] + "0"), a.history(right["id"]), b.quarantine(left["id"], "test"),
               a.confirm(pending["id"], 1), a.update(right["id"], content="tamper")):
        with pytest.raises(KeyError):
            await op
    # A file accidentally copied to the wrong folder cannot change the owner.
    a.store.write(right)
    await a.initialize()
    assert "通用" in await a.recall("折线图") and "健康" not in await a.recall("折线图")
    assert "健康" in await b.recall("折线图") and "通用" not in await b.recall("折线图")
    assert (await a.list())["candidates"] == []
    assert len((await b.list())["candidates"]) == 1
    assert not await a.db.fetchone("SELECT 1 FROM memories")
    a.search.reranker = b.search.reranker = Ranker()
    await a.set_remote({"enabled": True})
    await a.initialize()
    assert a.remote_enabled and not b.remote_enabled


async def test_legacy_untagged_markdown_sqlite_tagged_only_once(pair):
    a, b = pair
    for i, service in enumerate((a, b)):
        legacy = MemoryService(service.db)
        active = await enabled(legacy, f"旧文件{i}")
        active.pop("workspace")
        legacy.store.write(active)
        await legacy.db.execute("UPDATE memories SET data_json=?", (dumps(active),))
        if i:
            legacy.store.path(active["id"]).unlink()
        await service.initialize()
        await service.initialize()
        state = await service.list()
        assert len(state["active"]) == 1 and state["active"][0]["workspace"] == service.workspace
        assert state["active"][0]["title"] == f"旧文件{i}"
        assert service.store.read(service.store.path(active["id"]))["workspace"] == service.workspace
        await service.quarantine(active["id"], "disabled")
        await service.initialize()
        assert await service.recall("旧文件") == ""


async def test_general_confirmation_version_refusal_and_no_old_button(general):
    app = general
    first = (await app.memory_propose(dict(title="展示方式", summary="趋势折线图", content="趋势折线图",
                                          source_ref="本人", applicability="数据")))["memory"]
    approved = await app.memory_approve({**decision(first), "decision": "confirmed"})
    assert approved["memory"]["review"]["decision"] == "confirmed" and "checks" not in approved["memory"]["review"]
    with pytest.raises(ValueError):
        await app.memory_quarantine({**decision(first), "expected_status": "candidate", "reason": "declined"})
    rev = await app.memory_service.update(first["id"], summary="趋势柱形图", content="趋势柱形图")
    assert "折线图" in await app.memory_service.recall("趋势")
    await app.memory_quarantine({**decision(rev), "expected_status": "candidate", "reason": "declined"})
    assert "折线图" in await app.memory_service.recall("趋势")
    next_rev = await app.memory_service.update(first["id"], summary="趋势曲线图", content="趋势曲线图")
    newer = await app.memory_service.update(next_rev["id"], content="趋势曲线图（含日期）")
    with pytest.raises(ValueError):
        await app.memory_approve({**decision(next_rev), "decision": "confirmed"})
    await app.memory_approve({**decision(newer), "decision": "confirmed"})
    assert "折线图" not in await app.memory_service.recall("趋势")
    assert (await app.memory_service.get(first["id"]))["status"] == "superseded"


async def test_general_reflection_preserves_qualifier_rechecks_source_and_suppresses_rejection(general):
    app = general
    cid = (await app.conversation_create({}))["conversation"]["id"]
    text = "如果用平板写报告，我喜欢先看折线图。"
    payload = {"memories": [
        {"title": "凭空发明", "content": "任何时候都要柱状图", "quote": "先看折线图"},
        {"title": "假话", "content": "回答详细些", "quote": "我想详细"},
        {"content": "没有原话"},
    ], "core_updates": {"chart": "折线图"}}
    model = AsyncMock(return_value=dumps(payload))

    async def reflect():
        run = await app._new_run(cid, text, "normal")
        return await app.memory_service.reflect(user_text=text, assistant_text="不相关", model=model, run_id=run["id"])

    (note,) = await reflect()
    assert note["preference"]["quote"] == text and "如果" in note["summary"] and "柱状" not in str(note)
    assert not note["core_key"] and (await app.memory_list({}))["candidates"][0]["source_verified"]
    assert "}}.\\n" not in model.call_args.args[0]
    await app.memory_quarantine({**decision(note), "reason": "declined", "expected_status": "candidate"})
    assert not await reflect()
    assert not (await app.memory_list({}))["candidates"]
    assert not app.memory_service.should_reflect("谢谢", "以后我会记住你的喜好。" * 120)
    assert not app.memory_service.should_reflect("请不要记住我的个人习惯", "")


async def test_general_missing_original_cannot_confirm(general):
    cid = (await general.conversation_create({}))["conversation"]["id"]
    text = "我习惯用圆点列出摘要"
    run = await general._new_run(cid, text, "normal")
    model = AsyncMock(return_value=dumps({"memories": [{"quote": text, "content": text}]}))
    (note,) = await general.memory_service.reflect(user_text=text, assistant_text="知道了", model=model, run_id=run["id"])
    await general.db.execute("UPDATE runs SET user_message='已删除' WHERE id=?", (run["id"],))
    assert not (await general.memory_list({}))["candidates"][0]["source_verified"]
    with pytest.raises(ValueError):
        await general.memory_service.confirm(note["id"], 1)


async def test_filters_run_before_vectors_ranker_and_read(pair, monkeypatch):
    a, b = pair
    monkeypatch.setattr(b, "today", lambda: date(2026, 10, 3))
    day = "2026-10-05"
    await enabled(a, "同名折线图")
    await b.create(title="待定折线图", summary="待定", content="待定")
    await enabled(b, "过期折线图", preference={"through": "2026-10-04"})
    await enabled(b, "未来折线图", preference={"starts_on": "2026-10-06"})
    await enabled(b, "核心折线图", core_key="style")
    await enabled(b, "长期折线图", preference={"scope": "display"})
    await enabled(b, "临时折线图", preference={"scope": "display", "starts_on": day, "through": day})
    old = await enabled(b, "旧版折线图")
    newer = await b.update(old["id"], title="新版折线图", summary="新版折线图", content="新版折线图")
    await b.confirm(newer["id"], newer["revision"])
    disabled = await enabled(b, "停用折线图")
    await b.quarantine(disabled["id"], "disabled")
    engine = Encoder()
    ranker = Ranker()
    search = MemorySearch(b.catalog, engine, workspace=b.workspace, reranker=ranker)
    actual = await search.recall("折线图", day=day)
    assert {m["title"] for m in actual} == {"新版折线图", "临时折线图"}
    assert len(engine.sent) == 2 and len(ranker.calls[0][1]) == 2
    assert all(("新版" in text or "临时" in text) for text in engine.sent)
    await search.recall("折线图", day=day)
    assert len(engine.sent) == 2
    after = await search.recall("折线图", day="2026-10-06")
    assert {m["title"] for m in after} == {"新版折线图", "未来折线图", "长期折线图"}


@pytest.mark.parametrize("failure", [TimeoutError(), [], [float("nan")], [-1], [2], [0.8, 0.7]])
async def test_failed_or_malformed_rerank_keeps_local_result(pair, failure):
    a, _ = pair
    await enabled(a, "折线图")
    ranker = Ranker(failure)
    search = MemorySearch(a.catalog, Encoder(), reranker=ranker)
    assert (await search.recall("折线图"))[0]["title"] == "折线图"
    assert search.usage["fallback"] == 1
    ranker.result = [0.0001]
    assert not await search.recall("折线图")
    assert search.usage["abstained"] == 1


async def test_remote_only_by_choice_no_payload_leakage(pair):
    a, _ = pair
    note = await enabled(a, "折线图", content="完整正文不外发")
    ranker = a.search.reranker = Ranker()
    a.search.embedding = Encoder()
    assert "折线图" in await a.recall("折线图")
    assert not ranker.calls
    await a.set_remote({"enabled": True})
    await a.recall("查看趋势")
    assert ranker.calls == [("查看趋势", ["折线图\n折线图"])]
    assert note["id"] not in str(ranker.calls)
    for text in ("血压121/77", "血糖6.1", "我体重六十五公斤", "手机13000000000", "邮箱demo@example.invalid", "密钥abc",
                 "折线图\n上一条消息", "https://example.invalid", "折线图" * 110):
        assert "折线图" in await a.recall(text)  # local encoding is still available
    await a.recall("查看趋势", local_only=True)
    assert len(ranker.calls) == 1
    await enabled(a, "折线图 体重62kg")
    await a.recall("折线图")
    assert len(ranker.calls) == 1
    await a.set_remote({"enabled": False})
    assert not (await a.list())["retrieval"]["remote_enabled"]


async def test_late_result_cannot_restore_replaced_note(pair):
    a, _ = pair
    note = await enabled(a, "折线图")
    started, finish = asyncio.Event(), asyncio.Event()

    class Blocked:
        async def score(self, query, documents):
            started.set()
            await finish.wait()
            return [0.8]

    search = MemorySearch(a.catalog, reranker=Blocked())
    result = asyncio.create_task(search.recall("折线图"))
    await asyncio.wait_for(started.wait(), 2)
    await a.quarantine(note["id"], "disabled")
    finish.set()
    assert not await result


async def test_disabled_encoder_still_allows_fts_and_no_unknown_hits(pair):
    a, _ = pair
    await enabled(a, "我喜欢折线图")
    encoder = Encoder()
    encoder.embed_documents = AsyncMock(side_effect=RuntimeError("missing model"))
    search = MemorySearch(a.catalog, encoder)
    assert (await search.recall("折线图"))[0]["title"] == "我喜欢折线图"
    assert not await search.recall("我喜欢什么音乐")
    assert search.usage["vector_fallback"] == 2


def test_named_rerank_config_never_mixes_with_other_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("RERANKER_API_KEY", "sentinel")
    path = tmp_path / ".env"
    config = Settings(memory_reranker_env=path, memory_reranker_enabled=True)
    assert configured_reranker(config) is None
    path.write_text("RERANKER_API_KEY=test\nRERANKER_BASE_URL=https://other.invalid\n", encoding="utf8")
    assert configured_reranker(config) is None
    path.write_text("RERANKER_API_KEY=test\nUNRELATED_TEST=dummy\n", encoding="utf8")
    ranker = configured_reranker(config)
    assert isinstance(ranker, BGEReranker) and ranker.model == "BAAI/bge-reranker-v2-m3"
    assert configured_reranker(Settings(memory_reranker_env=path, memory_reranker_enabled=True, model_demo=True)) is None


@pytest.mark.parametrize("text", ["请记住，只有值夜班才午休记录饮食。", "请记住，如果我值夜班，就在午休记录饮食。",
                                 "请记住，工作日午休记录饮食，周末睡前记录饮食。", "请记住，如果下雨就去商场散步。"])
async def test_explicit_conditions_are_retrievable_but_never_daily_defaults(app, text):
    proposal = await offer(app, text)
    assert not proposal["core_key"] and proposal["preference"]["scope"] == "note"
    assert proposal["preference"]["quote"] == text and proposal["summary"] == text[4:-1]
    await app.memory_approve(decision(proposal))
    assert not await app.memory_service.render_core()
    assert all("午休" not in s["title"] and "睡前" not in s["title"] for s in (await new_plan(app))["steps"])


async def test_mixed_explicit_style_and_free_note_recall_disable_across_threads(app):
    text = "请记住，回答简短一点，复诊前把问题按重要性排好。"
    reply, _, seen = await turn(app, text)
    assert not seen and "简短" in reply and "参考" in reply
    state = await app.memory_list({})
    assert "简短" in state["core"] and len(state["candidates"]) == 1
    (proposal,) = state["candidates"]
    assert proposal["content"] == "复诊前把问题按重要性排好"
    assert not await app.memory_service.recall("复诊前")
    await app.memory_approve(decision(proposal))
    await app.memory_service.initialize()
    app.cid = (await app.conversation_create({}))["conversation"]["id"]
    _, _, seen = await turn(app, "复诊前怎么准备？", tool("skill_read", name="visit-review"),
                             tool("health_summary", days=7), "可以列出问题。")
    assert "按重要性" in seen[0][0]["content"] and text not in str(seen)
    await app.memory_quarantine(decision(proposal))
    assert not await app.memory_service.recall("复诊前")
    assert "简短" in await app.memory_service.render_core()


async def test_note_rejection_suppresses_a_repeat_but_allows_explicit_retry(app):
    run = await app._new_run(app.cid, "我喜欢用折线图看一周的趋势。", "normal")
    result = await app.memory_service.offer_note(run, origin="inferred")
    (candidate,) = (await app.memory_list({}))["candidates"]
    assert candidate["id"] == result["id"]
    await app.memory_quarantine(decision(candidate))
    repeated = await app._new_run(app.cid, "我喜欢用折线图看一周的趋势", "normal")
    assert (await app.memory_service.offer_note(repeated, origin="inferred"))["status"] == "suppressed"
    assert not (await app.memory_list({}))["candidates"]
    requested = await offer(app, "请记住，我喜欢用折线图看一周的趋势。")
    assert requested["id"] != candidate["id"]
    await app.memory_approve(decision(requested))
    await turn(app, "请记住，我喜欢用折线图看一周的趋势。")
    assert (await app.memory_list({}))["active_count"] == 1
    assert not (await app.memory_list({}))["candidates"]


async def test_expired_open_note_and_future_not_retrievable(app, monkeypatch):
    start = app.today
    proposal = await offer(app, "请记住，明天我想用折线图看趋势。")
    await app.memory_approve(decision(proposal))
    assert not await app.memory_service.recall("折线图")
    monkeypatch.setattr(app.memory_service, "today", lambda: start + timedelta(days=1))
    assert "折线图" in await app.memory_service.recall("折线图")
    monkeypatch.setattr(app.memory_service, "today", lambda: start + timedelta(days=2))
    assert not await app.memory_service.recall("折线图")
    assert (await app.memory_list({}))["archived"][0]["archive_reason"] == "expired"


async def test_real_user_quote_has_priority_over_model_and_only_one_reflection(app):
    text = "如果我值夜班，我通常只在午休记录饮食。"
    run = await app._new_run(app.cid, text, "normal")
    response = ModelReply(dumps({"memories": [{"quote": "午休记录饮食", "title": "每天", "content": "每天午休记录饮食",
                                               "summary": "用户确诊高血压"}]}), None, [], {})
    with patch.object(ModelClient, "complete", AsyncMock(return_value=response)) as complete:
        await app._post_run(run, {"final_message": {"content": "助手猜的另一个时间"}})
        await app._post_run(run, {"final_message": {"content": "好的"}})
        assert complete.await_count == 1
    (proposal,) = (await app.memory_list({}))["candidates"]
    assert proposal["source_verified"] and "夜班" in proposal["content"]
    assert "每天" not in str(proposal) and "确诊" not in str(proposal)
    await app.memory_approve(decision(proposal))
    assert not await app.memory_service.render_core() and not app.profile["conditions"]
    assert "夜班" in await app.memory_service.recall("记录饮食")


async def test_no_extra_call_for_chitchat_or_inferred_record(app):
    with patch.object(ModelClient, "complete", AsyncMock()) as complete:
        for text in ("今天我刚吃完晚餐，出去走走。", "我刚才跟同事打了好久的电话。", "我今天心情不错，谢谢你的帮助。",
                     "你能帮我解释一下这个指标吗？", "不用记住，我一般在午休记录饮食。", "我这次的血糖6.1"):
            await app._post_run(await app._new_run(app.cid, text, "normal"), {"final_message": {"content": "好的"}})
        complete.assert_not_awaited()
    assert not (await app.memory_list({}))["candidates"]


async def test_readonly_and_local_model_never_send_to_reranker(app):
    item = await offer(app, "请记住，复诊前把问题排个序")
    await app.memory_approve(decision(item))
    store = app.memory_service
    ranker = store.search.reranker = Ranker()
    await store.set_remote({"enabled": True})
    for which in ["read", "help", "hold", "medical"]:
        token = intent.set(which)
        try:
            assert "复诊前" in await store.recall("复诊前")
        finally:
            intent.reset(token)
    token = engine.set("qwen")
    try:
        assert not await store.recall("复诊前")
    finally:
        engine.reset(token)
    assert not ranker.calls
    assert await store.recall("复诊前")
    assert len(ranker.calls) == 1


async def test_two_weekdays_interleaved_never_change_accepted_tasks_or_another_day(app):
    start = app.today + timedelta(days=(1 - app.today.weekday()) % 7)
    days = [start + timedelta(days=offset) for offset in (0, 2, 7, 9)]
    plan = (await app.plans.create(
        {"title": "饮食安排", "goal": "整理饮食", "steps": [{"title": f"{d} 晚饭后记录饮食"} for d in days]},
        {"id": None, "conversation_id": app.cid, "user_message": "晚饭后"},
    ))["task"]
    await app.task_plan_accept({"task_id": plan["id"]})
    await move(app, plan, 0, "午休")
    await move(app, plan, 1, "睡前")
    assert not (await app.memory_list({}))["candidates"]
    for index, weekday, slot in ((2, 1, "午休"), (3, 3, "睡前")):
        await move(app, plan, index, slot)
        before = await app.task_service.get(plan["id"])
        (item,) = (await app.memory_list({}))["candidates"]
        assert item["source_verified"] and item["preference"]["weekday"] == weekday
        assert {date.fromisoformat(e["date"]).weekday() for e in item["preference"]["edits"]} == {weekday}
        assert slot in item["summary"]
        await app.memory_approve(decision(item))
        assert await app.task_service.get(plan["id"]) == before
    draft = (await app.plans.draft({"topic": "diet", "days": 7}))["task"]
    for step in draft["steps"]:
        which = date.fromisoformat(step["title"][:10]).weekday()
        assert ("午休" in step["title"]) == (which == 1)
        assert ("睡前" in step["title"]) == (which == 3)
    await app.memory_service.refresh_suggestion()
    assert not (await app.memory_list({}))["candidates"]
    assert not (await app.summary({}))["record_count"]


async def test_general_standalone_request_works_offline_and_keeps_weekdays(general):
    cid = (await general.conversation_create({}))["conversation"]["id"]
    with patch.object(ModelClient, "complete", AsyncMock(side_effect=AssertionError("unexpected model call"))):
        reply = await general.conversation_send({"conversation_id": cid, "content": "请记住，只有写周报时才用表格。"})
    assert reply["run"]["status"] == "completed"
    (item,) = (await general.memory_list({}))["candidates"]
    assert item["preference"]["conversation_id"] == cid and item["source_verified"]
    assert not await general.memory_service.recall("写周报")
    await general.memory_approve({**decision(item), "decision": "confirmed"})
    assert "只有写周报时" in await general.memory_service.recall("写周报")
    assert not await general.memory_service.render_core()


async def test_general_agent_cannot_read_pending_expired_rejected_or_promote_condition(general, monkeypatch):
    store = general.memory_service
    cid = (await general.conversation_create({}))["conversation"]["id"]
    run = await general._new_run(cid, "如果我写周报，我更喜欢中文。", "normal")

    async def call(name, **args):
        return await general.tool_call(name, args, run_id=run["id"], mode="normal")

    note = (await call("core_memory_update", key="lang", value="中文"))["candidate"]
    assert not note["core_key"] and "如果" in note["content"]
    assert not (await call("memory_list", status="candidates"))["memories"]
    with pytest.raises(ValueError):
        await call("memory_read", memory_id=note["id"])
    await store.confirm(note["id"], note["revision"])
    assert (await call("memory_read", memory_id=note["id"]))["memory"]["id"] == note["id"]
    await store.quarantine(note["id"], "disabled")
    assert not (await call("memory_list", status="quarantined"))["memories"]
    with pytest.raises(ValueError):
        await call("memory_read", memory_id=note["id"])
    expired = await store.create(title="不能使用", summary="过期", content="过期", preference={"through": "2020-01-01"})
    with pytest.raises(ValueError, match="过期"):
        await store.confirm(expired["id"], 1)
    assert (await store.list())["archived"][0]["archive_reason"] == "expired"


async def test_revision_cannot_restore_disabled_base_but_manual_revision_still_possible(pair):
    store, _ = pair
    note = await enabled(store, "折线图")
    pending = await store.update(note["id"], content="柱形图")
    await store.quarantine(note["id"], "disabled")
    with pytest.raises(ValueError):
        await store.confirm(pending["id"], pending["revision"])
    assert not await store.recall("折线图")
    corrected = await store.update(note["id"], content="条形图", summary="条形图")
    await store.confirm(corrected["id"], corrected["revision"])
    assert "条形图" in await store.recall("条形图")


async def test_pending_weekday_evidence_can_wait_behind_one_other_suggestion(app):
    start = app.today + timedelta(days=(1 - app.today.weekday()) % 7)
    days = [start + timedelta(days=i) for i in (0, 2, 7, 9)]
    plan = (await app.plans.create(
        {"title": "饮食", "goal": "整理饮食", "steps": [{"title": f"{d} 晚饭后记录饮食"} for d in days]},
        {"conversation_id": app.cid, "user_message": "晚饭后", "id": None},
    ))["task"]
    await app.task_plan_accept({"task_id": plan["id"]})
    for i, slot in enumerate(("午休", "睡前", "午休", "睡前")):
        await move(app, plan, i, slot)
    (first,) = (await app.memory_list({}))["candidates"]
    assert first["preference"]["weekday"] == 1
    await app.memory_approve(decision(first))
    (second,) = (await app.memory_list({}))["candidates"]
    assert second["preference"]["weekday"] == 3
    await app.memory_quarantine(decision(second))
    await app.memory_service.refresh_suggestion()
    assert not (await app.memory_list({}))["candidates"]


async def test_weekday_temp_long_term_order(app):
    day = app.today
    friday = day + timedelta(days=(4 - day.weekday()) % 7)
    period = str(friday)
    items = [
        {"core_key": "routine.diet", "updated_at": "a", "content": "午休",
         "preference": {"scope": "routine.diet", "slot": "午休"}},
        {"core_key": "routine.diet.weekday.4", "updated_at": "b", "content": "周五睡前",
         "preference": {"scope": "routine.diet", "slot": "睡前", "weekday": 4}},
        {"core_key": "routine.diet.temporary", "updated_at": "c", "content": "早饭后",
         "preference": {"scope": "routine.diet", "slot": "早饭后", "starts_on": period, "through": period}},
    ]
    for offset, target in [(0, "早饭后"), (1, "午休"), (7, "周五睡前")]:
        selected = app.memory_service.effective(items, str(friday + timedelta(days=offset)))
        assert selected["routine.diet"]["content"] == target


async def test_legacy_remember_and_main_tool_use_one_original_no_double_reflection(general):
    cid = (await general.conversation_create({}))["conversation"]["id"]
    text = "如果我在出差时写报告，先列问题再讲数据。"
    run = await general._new_run(cid, text, "normal")
    fields = dict(title="所有报告", summary="先列问题", content="都要先列问题")
    item = await general.remember(**fields, run_id=run["id"])
    assert "出差时" in item["content"] and not item["core_key"]
    assert item["preference"]["quote"] == text and item["preference"]["conversation_id"] == cid
    model = AsyncMock(side_effect=AssertionError("a second reflection is unnecessary"))
    assert not await general.memory_service.reflect(user_text=text, assistant_text="好的", model=model, run_id=run["id"])
    model.assert_not_awaited()
    await general.memory_service.quarantine(item["id"], "declined")
    repeat = await general._new_run(cid, text, "normal")
    with pytest.raises(ValueError, match="本轮未新增"):
        await general.tool_call("memory_create", {"title": "顺序", "summary": "问题", "content": "先列问题"},
                                run_id=repeat["id"], mode="normal")
    for message in ("请不要记住，我平时会用表格。", "我喜欢图示，但请别保存这句话。"):
        run = await general._new_run(cid, message, "normal")
        with pytest.raises(ValueError, match="本轮不保存"):
            await general.remember(**fields, run_id=run["id"])
    assert not (await general.memory_list({}))["candidates"]


async def test_general_single_idea_not_duplicated_as_always_on_core(general):
    cid = (await general.conversation_create({}))["conversation"]["id"]
    text = "我习惯用折线图看每个月的开销。"
    run = await general._new_run(cid, text, "normal")
    model = AsyncMock(return_value=dumps({
        "memories": [{"content": "看图", "quote": "习惯用折线图"}],
        "core_updates": {"chart": "折线图"},
    }))
    (item,) = await general.memory_service.reflect(user_text=text, assistant_text="", run_id=run["id"], model=model)
    assert item["content"] == text[:-1] and not item["core_key"]
    await general.memory_service.quarantine(item["id"], "declined")
    repeat = await general._new_run(cid, text, "normal")
    assert not await general.memory_service.reflect(user_text=text, assistant_text="", run_id=repeat["id"], model=model)
    assert not (await general.memory_list({}))["candidates"]


async def test_core_removal_through_tool_retires_the_matching_version(general):
    cid = (await general.conversation_create({}))["conversation"]["id"]
    run = await general._new_run(cid, "我希望回答用中文。", "normal")
    note = (await general.tool_call("core_memory_update", {"key": "Lang", "value": "中文"},
                                    run_id=run["id"], mode="normal"))["candidate"]
    await general.memory_service.confirm(note["id"], note["revision"])
    assert "中文" in await general.memory_service.render_core()
    await general.tool_call("core_memory_remove", {"key": "Lang"}, run_id=run["id"], mode="normal")
    assert not await general.memory_service.render_core()
    assert not (await general.memory_list({}))["active"]
    assert (await general.memory_service.get(note["id"]))["status"] == "archived"

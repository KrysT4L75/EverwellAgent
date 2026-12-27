"""虚构用户的离线端到端检查，同时给真实模型验收脚本提供一致的临时 Host。"""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import dotenv

sys.dont_write_bytecode = True
BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
with patch.object(dotenv, "load_dotenv", return_value=False):
    from everwell.agent import ModelClient, ModelReply
    from everwell.application import Application
    from everwell.care import BASE_URL, MODEL
    from everwell.config import Settings
    from everwell.secrets import SecretStore
    from everwell.server import create_app

PREFERENCE = "晚饭后记录饮食"
PACKAGE = "chronic-care"
SOURCE = BACKEND / "everwell" / "skills" / PACKAGE / "SKILL.md"


async def seed_preference(host):
    cid = (await host.conversation_create({"title": "记录习惯"}))["conversation"]["id"]
    await host.conversation_send({"conversation_id": cid, "content": "请记住，以后" + PREFERENCE})
    (candidate,) = (await host.memory_list({}))["candidates"]
    assert candidate["source_verified"] and candidate["core_key"] == "routine.diet"
    await host.memory_approve({"memory_id": candidate["id"], "revision": candidate["revision"]})


@asynccontextmanager
async def running(settings):
    server = create_app(Application(settings))
    async with server.router.lifespan_context(server):
        yield server.state.care


@asynccontextmanager
async def simulated_review(host, pending, *, reject_first=False):
    """只验证审批、排期参数和查重。用列表模拟调度器，不在电脑上设置提醒。"""
    async def capture(fields):
        item = {
            **fields, "status": "active", "id": "review-test",
            "schedule": {k: fields[k] for k in ("run_at", "kind", "timezone")},
        }
        pending.append(item)
        return {"automation": item}

    async def events(method, params):
        nonlocal reject_first
        if method != "approval.required":
            return
        if params["tool_name"] not in {"automation_create", "health_correct", "health_log", "care_profile_update", "task_update"}:
            raise AssertionError("意外的审批类型")
        decision = host.approval_deny if reject_first else host.approval_approve
        reject_first = False
        await decision({"approval_id": params["id"]})

    async def current(params):
        return {"automations": pending}

    with (
        patch.object(host, "broadcast", events),
        patch.object(host, "automation_create", capture),
        patch.object(host, "automation_list", current),
    ):
        yield


async def check(root):
    settings = Settings(
        data_dir=root / "data", workspace_dir=root / "work", user_skills_dir=root / "skills",
        provider="deepseek", api_key="mock-only", model=MODEL, base_url=BASE_URL,
        memory_embedding_model="", memory_embedding_api_key="", computer_enabled=False, benchmark_container=False,
    )
    milestones = {}
    pending = []
    _, instructions = Application._parse_skill_document(SOURCE.read_text(encoding="utf-8"))

    async def scripted(self, messages, extra_tools=None, base_tools=None, **kwargs):
        def reply(text=None, tool=None, **params):
            calls = [{"id": f"test-{len(messages)}", "name": tool, "arguments": params}] if tool else []
            return ModelReply(text, None, calls, {"total_tokens": 10})

        last = messages[-1]
        prompt = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        if last["role"] == "user":
            milestones[prompt] = messages[0]["content"]
            assert instructions.strip() in milestones[prompt]
            assert PREFERENCE in milestones[prompt]
            names = {t["function"]["name"] for t in base_tools}
            assert "health_summary" in names and "shell" not in names
            if prompt == "制定计划":
                assert "health_log" not in names
                return reply(tool="task_create", title="七天饮食记录", goal="记录饮食",
                             steps=[{"title": f"{day} 晚饭后记录饮食"} for day in days])
            if prompt == "新会话":
                return reply(tool="task_list")
            if prompt == "安排复盘":
                return reply(tool="automation_create", task_id=tid, run_at=days[-1] + "T21:00:00+08:00")
            return reply(tool="task_get", task_id=tid)
        if last.get("name") == "task_list":
            [task] = json.loads(last["content"])["tasks"]
            return reply(tool="task_get", task_id=task["id"])
        if last.get("name") == "task_get":
            task = json.loads(last["content"])["task"]
            assert task["id"] == tid and len(task["steps"]) == 7
            if prompt == "新会话":
                assert "七天饮食记录" not in milestones[prompt]
                return reply("查到已接受的七天任务")
            return reply(tool="task_update", task_id=tid, steps=changes[prompt])
        return reply("处理结束")

    with (
        patch.object(ModelClient, "complete", scripted),
        patch.object(SecretStore, "get", return_value=""),
        patch.object(SecretStore, "permission_signing_key", return_value=None),
    ):
        async with running(settings) as app, simulated_review(app, pending):
            today = date.fromisoformat((await app.calendar({}))["today"])
            days = [str(today + timedelta(days=i)) for i in range(-2, 5)]
            changes = {
                "第一天完成": [{"id": "d1", "status": "completed", "result": "面和青菜"}],
                "第三天跳过": [{"id": "d3", "status": "skipped", "result": "主动跳过"}],
                "临时改期": [{"id": f"d{i+1}", "title": f"{days[i]} 午休记录饮食"} for i in (3, 4)],
                "第二天补记": [{"id": "d2", "status": "completed", "result": "补记晚饭"}],
            }
            snapshot = await app.rsi.snapshot(PACKAGE)
            assert snapshot["skill"]["instructions"] == instructions.strip()
            await seed_preference(app)
            cid = (await app.conversation_create({}))["conversation"]["id"]
            plan = await app.conversation_send({"conversation_id": cid, "content": "制定计划", "mode": "plan"})
            tid = plan["plan_task_id"]
            assert (await app.task_get({"task_id": tid}))["task"]["status"] == "pending"
            await app.task_plan_accept({"task_id": tid})
            assert not (await app.automation_list({}))["automations"]
            for prompt in ("第一天完成", "第三天跳过", "临时改期"):
                await app.conversation_send({"conversation_id": cid, "content": prompt})
            print("计划与执行各自的工具范围正确，接受计划后无自动排期")

        async with running(settings) as app:
            assert (await app.rsi.snapshot(PACKAGE))["version"] == snapshot["version"]
            task = (await app.task_get({"task_id": tid}))["task"]
            assert [s["status"] for s in task["steps"]] == ["completed", "pending", "skipped"] + ["pending"] * 4
            assert [s["id"] for s in task["steps"] if "午休" in s["title"]] == ["d4", "d5"]
            other = (await app.conversation_create({}))["conversation"]["id"]
            result = await app.conversation_send({"conversation_id": other, "content": "新会话"})
            assert result["content"] == "查到已接受的七天任务"
            print("重启并换会话后查回七天计划，临时改期保留，长期偏好没有被覆盖")
            async with simulated_review(app, pending, reject_first=True):
                for expected in (0, 1, 1):
                    await app.conversation_send({"conversation_id": cid, "content": "安排复盘"})
                    assert len(pending) == expected
                assert tid in pending[0]["prompt"] and pending[0]["conversation_id"] == cid
            print("拒绝、同意和重复排期均符合预期，仅模拟捕获一条，无实际提醒")
            await app.conversation_send({"conversation_id": cid, "content": "第二天补记"})
            updated = (await app.task_get({"task_id": tid}))["task"]["steps"]
            assert len(updated) == 7 and updated[1]["status"] == "completed"
            assert updated[0] == task["steps"][0] and updated[2:] == task["steps"][2:]
            assert not (await app.memory_list({}))["candidates"]
            assert await app.memory_service.core_entries() == {"routine.diet": PREFERENCE}
            print("补记只修改第二天，其他六天不变，临时信息未进入记忆候选")
            await app.skill_set_enabled({"name": PACKAGE, "scope": "project", "enabled": False})
        async with running(settings) as app:
            assert not next(skill for skill in await app._skills() if skill["name"] == PACKAGE)["enabled"]
            await app.skill_delete({"name": PACKAGE, "scope": "project"})
        async with running(settings) as app:
            assert not any(skill["name"] == PACKAGE for skill in await app._skills())
            print("停用和删除均在重启后保留")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="everwell-week-") as temp:
        asyncio.run(asyncio.wait_for(check(Path(temp)), timeout=40))

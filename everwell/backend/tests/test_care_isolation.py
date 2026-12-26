"""Exercise both real WebSocket routes with temporary storage and no external services."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import dotenv
import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

with patch.object(dotenv, "load_dotenv", return_value=False):
    from everwell import care as care_module
    from everwell.agent import ModelClient
    from everwell.application import Application
    from everwell.care import BASE_URL, MODEL, CareApplication
    from everwell.config import Settings
    from everwell.secrets import SecretStore
    from everwell.server import create_app
    from everwell.util import now

_KEY = "synthetic-credential-for-isolation-test"


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    vault: dict[str, str] = {}
    monkeypatch.setattr(SecretStore, "get", lambda self, provider, **kwargs: vault.get(provider, ""))
    monkeypatch.setattr(SecretStore, "set", lambda self, provider, value: vault.__setitem__(provider, value))
    monkeypatch.setattr(SecretStore, "source", lambda self, provider: "fake" if provider in vault else "none")
    monkeypatch.setattr(SecretStore, "permission_signing_key", lambda self: b"X" * 32)
    attempts = []

    def unexpected_call(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("Offline test attempted to invoke a model or network transport")

    monkeypatch.setattr(ModelClient, "complete", unexpected_call)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", unexpected_call)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", unexpected_call)
    yield Settings(
        data_dir=tmp_path / "data",
        workspace_dir=tmp_path / "work",
        user_skills_dir=tmp_path / "general-skills",
        provider="openai",
        base_url="https://example.invalid",
        model="general-test-model",
        api_key="synthetic-general-key",
        web_dir=None,
        allowed_origins=("http://localhost:8765",),
        memory_embedding_model="",
        memory_embedding_api_key="",
        tavily_api_key="",
        computer_enabled=False,
        benchmark_container=False,
    )
    assert not attempts


class Rpc:
    """Record pushes arriving before each response, including events from other clients."""

    def __init__(self, ws):
        self.ws = ws
        self.events = []
        self.seq = 0

    def call(self, method: str, params: dict | None = None, *, error: int | None = None) -> dict:
        self.seq += 1
        self.ws.send_json({"jsonrpc": "2.0", "id": self.seq, "method": method, "params": params or {}})
        while True:
            msg = self.ws.receive_json()
            if "id" in msg:
                break
            self.events.append(msg)
        assert msg["id"] == self.seq
        if error is not None:
            assert msg["error"]["code"] == error, msg
            return msg["error"]
        assert "error" not in msg, msg
        return msg["result"]


def test_rpc_capabilities_and_skill_directories_are_disjoint(isolated):
    app = create_app(Application(isolated))
    with TestClient(app) as client, client.websocket_connect("/rpc") as ordinary, client.websocket_connect("/rpc/care") as patient:
        general, care = Rpc(ordinary), Rpc(patient)
        host = app.state.care
        assert host.settings.database != app.state.application.settings.database
        assert host.settings.user_skills_dir != isolated.user_skills_dir
        assert host.settings.workspace_dir != isolated.workspace_dir
        assert not host.settings.computer_enabled and host.permission_rules.signing_key is None
        assert app.state.application.permission_rules.signing_key is not None
        assert general.call("system.info")["model"] == isolated.model
        for method in (
            "medication.list",
            "medication.add",
            "medication.change",
            "health.log",
            "health.summary",
            "health.correct",
            "health.void",
            "care.plan.draft",
            "care.plan.reschedule",
            "care.preferences.discovery",
            "memory.undo",
            "care.profile.get",
            "care.visit.summary",
            "care.model.update",
            "guideline.search",
        ):
            general.call(method, error=-32601)
        for method in (
            "system.restart",
            "trace.get",
            "computer.status",
            "mcp.add",
            "skill.install",
            "extension.import.apply",
            "model_settings.update",
            "memory.propose",
            "run.recover",
            "automation.create",
            "conversation.delete",
        ):
            care.call(method, error=-32601)
        assert general.call("extension.list")["skills"] == []
        general.call("skill.install", {"name": "chronic-care", "scope": "user", "instructions": "Synthetic ordinary workspace marker."})
        assert len(general.call("extension.list")["skills"]) == 1
        installed = client.portal.call(host._skills)
        assert {item["name"] for item in installed} >= {"chronic-care", "visit-review"}
        for item in installed:
            assert item["scope"] == "project" and item["enabled"]
            assert Path(item["location"]).is_relative_to(host.settings.data_dir)
        assert host._instructions and "Synthetic ordinary workspace marker" not in host._instructions
        assert client.portal.call(app.state.application.db.fetchone, "SELECT name FROM sqlite_master WHERE name='health_records'") is None


def test_general_tools_still_available_with_optional_macos_helper(isolated):
    general = Application(replace(isolated, computer_enabled=True))
    tools = general.executor_type(general.settings, None, None, None, general.mcp_manager, general.computer)
    # Only exercise the tool catalog. Do not launch a helper or request OS permissions.
    with patch("everwell.computer.sys.platform", "darwin"):
        tools.activate_tools("computer_observe computer_click", "normal")
        names = {item["function"]["name"] for group in tools.tool_definitions("normal") for item in group}
        assert names >= {"read_file", "write_file", "list_files", "web_search", "shell", "computer_observe", "computer_click"}
        assert not CareApplication(general).computer.tool_definitions()


def test_medication_checkin_survives_restart_without_a_conversation(isolated):
    with TestClient(create_app(Application(isolated))) as client, client.websocket_connect("/rpc/care") as ws:
        care = Rpc(ws)
        today = care.call("medication.list")["today"]
        reminder = care.call("medication.add", {"label": "测试记录", "clock": "10:00", "first_day": today, "repeat": "daily"})
        care.call("medication.change", {"action": "skipped", "day": today, "id": reminder["id"]})
    app = create_app(Application(isolated))
    with TestClient(app) as client, client.websocket_connect("/rpc/care") as ws:
        assert Rpc(ws).call("medication.list")["history"][0]["result"] == "skipped"
        assert client.portal.call(app.state.care.db.fetchone, "SELECT 1 FROM conversations") is None
        assert client.portal.call(app.state.application.db.fetchone, "SELECT 1 FROM sqlite_master WHERE name='care_medication'") is None


def test_switching_default_provider_keeps_credentials_separate(isolated):
    default = replace(isolated, provider="deepseek", model=MODEL, base_url=BASE_URL)
    saved = {"provider": "openai", "model": "old-model", "base_url": None}
    assert ModelClient(default, saved)._credentials() == ("", "old-model", "https://api.openai.com/v1")
    client = ModelClient(default, {**saved, "api_key": "previous"})
    assert client._credentials() == ("previous", "old-model", "https://api.openai.com/v1")
    with pytest.raises(ValueError, match="服务地址"):
        ModelClient(default, {"provider": "qwen", "api_key": "another"})._credentials()


def test_source_install_preserves_existing_data_without_creating_empty_databases(isolated, tmp_path):
    from everwell import data_directory

    fresh = data_directory(tmp_path)
    assert fresh == tmp_path / ".everwell-v0.2.0"
    assert replace(isolated, data_dir=fresh).database == fresh / "everwell.db"
    old = tmp_path / ".koreagent-next"
    (old / "care").mkdir(parents=True)
    for folder in (old, old / "care"):
        database = folder / "koreagent-next.db"
        database.touch()
        assert replace(isolated, data_dir=folder).database == database
        assert not (folder / "everwell.db").exists()
    (tmp_path / ".everwell").mkdir()
    assert data_directory(tmp_path) == fresh
    fresh.mkdir()
    assert data_directory(tmp_path) == fresh


@pytest.mark.parametrize("name", [".everwell", ".koreagent-next"])
def test_default_checkout_keeps_patient_data_outside_project_and_respects_disabled_skill(isolated, tmp_path, monkeypatch, name):
    checkout = tmp_path / "synthetic-cloud-checkout"
    monkeypatch.setattr(care_module, "ROOT", checkout)
    settings = replace(isolated, data_dir=checkout / name)
    app = create_app(Application(settings))
    with TestClient(app) as client, client.websocket_connect("/rpc/care") as ws:
        host = app.state.care
        assert host.settings.database.is_relative_to(tmp_path)
        assert not host.settings.database.is_relative_to(checkout)
        assert app.state.application.settings.database.is_relative_to(checkout)
        Rpc(ws).call("care.profile.update", {"goals": ["测试目标"]})
        client.portal.call(host.skill_set_enabled, {"name": "visit-review", "scope": "project", "enabled": False})
    restarted = create_app(Application(settings))
    with TestClient(restarted) as client, client.websocket_connect("/rpc/care") as ws:
        assert Rpc(ws).call("care.profile.get")["profile"]["goals"] == ["测试目标"]
        installed = {item["name"]: item for item in client.portal.call(restarted.state.care._skills)}
        assert installed["chronic-care"]["enabled"] and not installed["visit-review"]["enabled"]


def test_two_workspaces_keep_conversations_and_live_pushes_separate(isolated):
    app = create_app(Application(isolated))
    with (
        TestClient(app) as client,
        client.websocket_connect("/rpc") as ordinary,
        client.websocket_connect("/rpc/care") as patient,
        client.websocket_connect("/rpc/care") as observer,
    ):
        general, care, other_care = Rpc(ordinary), Rpc(patient), Rpc(observer)
        gid = general.call("conversation.create", {"title": "普通窗口"})["conversation"]["id"]
        cid = care.call("conversation.create", {"title": "健康窗口"})["conversation"]["id"]
        general.call("conversation.get", {"conversation_id": cid}, error=-32000)
        care.call("conversation.get", {"conversation_id": gid}, error=-32000)
        assert [c["id"] for c in other_care.call("conversation.list")["conversations"]] == [cid]
        result = care.call("conversation.send", {"conversation_id": cid, "content": "我现在突然胸痛，呼吸困难"})
        rid = result["run"]["id"]
        assert result["run"]["source"] == "local" and result["run"]["status"] == "completed"
        assert result["result"]["steps"] == 0 and result["plan_task_id"] is None
        assert "120" in result["content"]
        assert any(source["url"] in result["content"] for source in care.call("guideline.sources")["sources"])
        assert [r["id"] for r in other_care.call("run.list")["runs"]] == [rid]
        assert general.call("run.list")["runs"] == []
        assert general.call("conversation.search", {"query": "胸痛"})["matches"] == []
        assert not general.events
        for channel in (care, other_care):
            assert any(event["method"] == "agent.event" and event["params"]["run_id"] == rid for event in channel.events)
        client.portal.call(app.state.application.broadcast, "conversation.updated", {"conversation_id": gid})
        # Each round trip drains all earlier notifications on that socket.
        for channel in (general, care, other_care):
            channel.call("conversation.list")
        assert any(event["params"]["conversation_id"] == gid for event in general.events)
        assert all(event["params"].get("conversation_id") != gid for channel in (care, other_care) for event in channel.events)
        assert not care.call("task.list")["tasks"] and not care.call("automation.list")["automations"]


def test_profile_health_and_skill_persistence_after_restart(isolated):
    args = {"metric": "weight", "unit": "kg", "value": 65, "measured_at": "2025-01-01T01:15Z", "request_id": "offline-1"}
    app = create_app(Application(isolated))
    with TestClient(app) as client, client.websocket_connect("/rpc/care") as ws:
        care = Rpc(ws)
        profile = care.call(
            "care.profile.update",
            {
                "conditions": [" 高血压 ", "高血压", "糖尿病"],
                "goals": ["按时记录"],
                "timezone": "America/New_York",
            },
        )["profile"]
        assert profile["conditions"] == ["高血压", "糖尿病"]
        assert client.portal.call(app.state.application.db.get_json, "care.profile") is None
        for invalid in ({"timezone": "Invalid/Zone"}, {"conditions": "错误类型"}, {"goals": [0]}, {"notes": "x" * 1501}, {"source": "unknown"}):
            care.call("care.profile.update", invalid, error=-32602)
        assert care.call("care.profile.get")["profile"] == profile
        assert care.call("care.calendar", {"start_date": "2025-01-01", "days": 1})["dates"] == [{"date": "2025-01-01", "weekday": "周三"}]
        lookup = care.call("guideline.search", {"query": "复诊准备"})
        assert {"dm.visit", "bp.visit"} <= {entry["id"] for entry in lookup["results"]}
        care.call("health.log", {**args, "source_ref": "untrusted"}, error=-32602)
        initial = care.call("health.log", args)
        assert not initial["duplicate"] and initial["record"]["timezone"] == "America/New_York"
        assert initial["record"]["measured_at"].startswith("2024-12-31T20:15")
        versions = {item["name"]: item["version"] for item in client.portal.call(app.state.care._skills)}
    restarted = create_app(Application(isolated))
    with TestClient(restarted) as client, client.websocket_connect("/rpc/care") as ws:
        care = Rpc(ws)
        assert care.call("care.profile.get")["profile"] == profile
        assert {item["name"]: item["version"] for item in client.portal.call(restarted.state.care._skills)} == versions
        assert care.call("health.log", args) == {"record": initial["record"], "duplicate": True}
        window = {"days": 1, "end_date": "2024-12-31"}
        assert care.call("health.summary", window)["records"] == [initial["record"]]
        assert not care.call("health.summary", {**window, "timezone": "UTC"})["records"]
        patch = {"record_id": initial["record"]["id"], "value": 64, "request_id": "offline-2"}
        updated = care.call("health.correct", patch)["record"]
        assert updated["supersedes"] == initial["record"]["id"]
        assert care.call("health.summary", window)["records"] == [updated]
        care.call("health.correct", {**patch, "request_id": "stale", "value": 63}, error=-32602)
        cancelled = care.call("health.void", {"record_id": updated["id"]})
        assert care.call("health.void", {"record_id": updated["id"]}) == {"record": cancelled["record"], "duplicate": True}
        assert care.call("health.summary", window)["record_count"] == 0


def test_offline_visit_sheet_only_includes_current_aggregate_values(isolated):
    with TestClient(create_app(Application(isolated))) as client, client.websocket_connect("/rpc/care") as ws:
        care = Rpc(ws)
        care.call("care.profile.update", {"conditions": ["糖尿病"], "goals": ["按计划记录"], "notes": "private-profile-note"})
        details = {"metric": "glucose", "unit": "mmol/L", "value": 6.7, "context": "fasting", "measured_at": "2025-01-03", "note": "private-note"}
        old = care.call("health.log", details)["record"]
        new = care.call("health.correct", {"record_id": old["id"], "value": 5.4})["record"]
        window = {"days": 7, "end_date": "2025-01-07"}
        report = care.call("care.visit.summary", window)["text"]
        assert all(term in report for term in ("糖尿病", "按计划记录", "空腹血糖", "5.4 mmol/L", "2025-01-03"))
        assert all(term not in report for term in ("private-note", "private-profile-note", "6.7", old["id"], new["id"], new["source_ref"]))
        care.call("health.void", {"record_id": new["id"]})
        assert "5.4 mmol/L" not in care.call("care.visit.summary", window)["text"]


def test_local_model_settings_do_not_expose_secrets_or_contact_provider(isolated, monkeypatch):
    with TestClient(create_app(Application(isolated))) as client, client.websocket_connect("/rpc/care") as ws:
        care = Rpc(ws)
        assert care.call("care.model.get") == {"configured": False, "provider": "deepseek", "model": MODEL, "base_url": BASE_URL}
        cid = care.call("conversation.create")["conversation"]["id"]
        care.call("conversation.send", {"conversation_id": cid, "content": "今天记了几次？"}, error=-32000)
        assert care.call("conversation.get", {"conversation_id": cid})["messages"] == []
        care.call("care.model.update", {"api_key": "too short"}, error=-32602)
        saved = care.call("care.model.update", {"api_key": _KEY})
        assert saved["configured"] and _KEY not in str(saved)
        assert care.call("care.model.get") == saved
        emergency = care.call("conversation.send", {"conversation_id": cid, "content": "我现在突然胸痛"})
        assert emergency["run"]["source"] == "local" and "120" in emergency["content"]

        def fail_save(*args):
            raise RuntimeError("Simulated storage failure for " + _KEY)

        monkeypatch.setattr(SecretStore, "set", fail_save)
        error = care.call("care.model.update", {"api_key": _KEY}, error=-32000)
        assert _KEY not in str(error) and _KEY not in str(care.events)


async def _propose(host: CareApplication, cid: str, value: str) -> None:
    # Seed the same source run used by real preference verification, without a model or background job.
    run = await host._new_run(cid, "请记住" + value, "normal")
    await host.propose_preference("routine", value, run)
    run.update(status="completed", completed_at=now(), stop_reason="completed")
    await host._save_run(run)


def test_stale_preference_review_and_rejected_replacement_preserve_approved_value(isolated):
    app = create_app(Application(isolated))
    with TestClient(app) as client, client.websocket_connect("/rpc") as ordinary, client.websocket_connect("/rpc/care") as patient:
        general, care = Rpc(ordinary), Rpc(patient)
        cid = care.call("conversation.create")["conversation"]["id"]
        first = "习惯早饭后记录饮食"
        client.portal.call(_propose, app.state.care, cid, first)
        (original,) = care.call("memory.list")["candidates"]
        review = {"memory_id": original["id"], "revision": original["revision"]}
        assert not care.call("memory.list")["active"]
        care.call("memory.approve", {"memory_id": original["id"]}, error=-32602)
        approved = care.call("memory.approve", review)["memory"]
        assert approved["review"]["decision"] == "confirmed" and "checks" not in approved["review"]
        client.portal.call(_propose, app.state.care, cid, "习惯午饭后记录饮食")
        (prior,) = care.call("memory.list")["candidates"]
        client.portal.call(_propose, app.state.care, cid, "习惯晚饭后记录饮食")
        (proposed,) = care.call("memory.list")["candidates"]
        assert proposed["id"] == prior["id"] and proposed["revision"] > prior["revision"]
        assert proposed["supersedes_id"] == original["id"]
        stale = {"memory_id": prior["id"], "revision": prior["revision"]}
        care.call("memory.approve", {**stale}, error=-32602)
        care.call("memory.quarantine", {**stale, "reason": "旧版本"}, error=-32602)
        care.call("memory.quarantine", {"memory_id": proposed["id"], "revision": proposed["revision"], "reason": "保留原偏好"})
        assert general.call("memory.list")["active_count"] == 0
        assert not general.call("memory.list")["candidates"]
    with TestClient(create_app(Application(isolated))) as client, client.websocket_connect("/rpc/care") as ws:
        state = Rpc(ws).call("memory.list")
        assert not state["candidates"] and [item["id"] for item in state["active"]] == [original["id"]]
        assert "早饭后记录饮食" in state["core"] and proposed["content"] not in state["core"]


@pytest.mark.parametrize("web", [False, True])
def test_origin_policy_on_both_routes(isolated, web):
    if web:
        directory = isolated.data_dir.parent / "web"
        directory.mkdir()
        isolated = replace(isolated, web_dir=directory)
    with TestClient(create_app(Application(isolated)), base_url="http://localhost:8765") as client:
        for route in ("/rpc", "/rpc/care"):
            rejected = ["https://untrusted.example", "null", "http://127.0.0.1:5173"]
            if web:
                rejected.extend(["http://127.0.0.1:5174", "file://"])
            for origin in rejected:
                with pytest.raises(WebSocketDisconnect) as denial:
                    with client.websocket_connect(route, headers={"host": "localhost:8765", "origin": origin}):
                        pytest.fail("Untrusted browser origin was accepted")
                assert denial.value.code == 1008
            accepted = ["http://localhost:8765"] if web else ["http://127.0.0.1:5174", "file://"]
            for origin in accepted:
                with client.websocket_connect(route, headers={"host": "localhost:8765", "origin": origin}) as ws:
                    assert Rpc(ws).call("conversation.list")["conversations"] == []

"""Local measurement specialist. Only the existing CareExecutor may perform a tool action."""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import subprocess
from contextvars import ContextVar
from datetime import date
from pathlib import Path

from .agent import ModelReply
from .config import ROOT
from .health import HEALTH_SCHEMAS, _validate
from .util import dumps, uid

LOCAL_MODEL = "Qwen3.5-4B · replay_ce"
engine: ContextVar[str] = ContextVar("care_engine", default="")
LOCAL_TOOLS = frozenset(("health_log", "health_summary", "health_correct"))
_TOPICS = {"glucose": r"血糖", "weight": r"体重", "blood_pressure": r"血压|高低压|收缩压|舒张压"}
_MORE = re.compile(
    r"计划|安排|每天|每日|每周|打卡|提醒|档案|偏好|记住|复盘|趋势|对比|平均|解释|几天|一周|最近|近\d+天|该怎么|正常|怎么办|建议|用药|服药|吃药|诊断|处方|风险"
)
FOLLOW = re.compile(r"^(?:是(?:空腹|餐后|随机|mmol|mg/)|单位|空腹|餐后|饭后|随机|mmol|mg/|毫摩|毫克|取消|不用了|先不记|不记|别记)", re.I)
EDIT = re.compile(r"更正|改错|抄错|改成|改为|修正|记错|改一下|改到")
WRITE = re.compile(r"记下|记到|记入|记一[下笔]|帮我记|记录|录入|补记|登记|存档|保存|新增|添加")
_SYSTEM = (
    "你是个人健康记录助手。今天是{today}，时区 {tz}。只输出当前一步，调用一个工具或用中文简短回答。"
    "查询要限定指标和指定日期。本人的实际测量在信息充分、有明确要求时申请记录，不能替别人记录、猜单位或编造时刻。"
    "更正前先查询，只有唯一匹配才可申请更正，只传有效 ID 和需要改变的字段。不能确定时先问。"
    "写入由环境审批。根据回执如实报告，拒绝或冲突后本轮停止，不再调用。"
)


def measurement_metric(text: str) -> str | None:
    matches = [k for k, pattern in _TOPICS.items() if re.search(pattern, text)]
    return matches[0] if len(matches) == 1 else None


def measurement_task(text: str) -> bool:
    return bool(len(text) <= 400 and not _MORE.search(text) and measurement_metric(text)
                and (re.search(r"\d|查|看|记录|登记|补记|更正|测量", text) or EDIT.search(text)))


def local_history(history: list[dict]) -> list[dict]:
    """Only join an immediate unit/context reply to the preceding local question."""
    visible = [m for m in history if m["role"] in ("assistant", "user") and not m.get("tool_calls")]
    tail = visible[-3:]
    if (len(tail) == 3 and all(m.get("name") == "care_qwen" for m in tail)
            and [m["role"] for m in tail] == ["user", "assistant", "user"]
            and FOLLOW.match(tail[-1]["content"]) and re.search("单位|空腹|餐后|随机", tail[-2]["content"] or "")
            and re.search(r"[?？]|请问|请补充", tail[-2]["content"] or "")):
        return tail
    return visible[-1:]


def paths() -> tuple[Path, Path] | None:
    """Paths come exclusively from the local installation. RPC callers cannot set them."""
    value = os.getenv("EVERWELL_V03_QWEN_HOME", "").strip()
    if not value:
        try:
            value = (ROOT / "runtime/qwen-home.txt").read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeError):
            return None
    home = Path(value).expanduser()
    python = home / ("venv/Scripts/python.exe" if os.name == "nt" else "venv/bin/python")
    if not home.is_absolute() or not all(p.is_file() for p in (
        python, home / "Qwen3.5-4B/config.json", home / "Qwen3.5-4B/tokenizer.json",
        home / "v3/replay_ce/adapter/adapter_config.json", home / "v3/replay_ce/adapter/adapter_model.safetensors",
    )):
        return None
    return python, home


class LocalInferenceError(RuntimeError):
    """Safe, fixed diagnostic from the isolated local worker."""


class LocalWorker:
    """A single lazy worker. Never reuse a half-read response after timeout or cancellation."""
    def __init__(self, cache: Path):
        self.cache = cache
        self.lock = asyncio.Lock()
        self.proc: asyncio.subprocess.Process | None = None
        self.idle: asyncio.TimerHandle | None = None

    @property
    def loaded(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def _start(self):
        files = paths()
        if not files:
            raise ValueError("尚未配置本机 Qwen 模型目录。")
        python, home = files
        self.cache.mkdir(parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "SYSTEMROOT", "COMSPEC", "WINDIR", "PATHEXT", "CUDA_PATH", "CUDA_VISIBLE_DEVICES", "LD_LIBRARY_PATH",
        }}
        for k in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR", "HF_HOME", "TORCH_HOME", "TRITON_CACHE_DIR",
                  "CUDA_CACHE_PATH", "TORCHINDUCTOR_CACHE_DIR"):
            env[k] = str(self.cache)
        env.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_PROGRESS_BARS="1",
                   USE_HUB_KERNELS="NO", TOKENIZERS_PARALLELISM="false")
        self.proc = await asyncio.create_subprocess_exec(
            str(python), "-IBu", "-X", "utf8", str(Path(__file__).with_name("qwen_worker.py")), str(home),
            cwd=self.cache, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )

    async def _stop(self):
        if self.idle:
            self.idle.cancel()
            self.idle = None
        proc, self.proc = self.proc, None
        if proc and proc.returncode is None:
            # Windows venv launchers can own a second Python process. Signal EOF to
            # the interpreter itself before terminating an unresponsive launcher.
            if proc.stdin:
                proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 6)
            except TimeoutError:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await asyncio.wait_for(proc.wait(), 3)

    async def close(self):
        async with self.lock:
            await self._stop()

    async def infer(self, messages: list[dict], tools: list[dict]) -> dict:
        async with self.lock:
            if self.idle:
                self.idle.cancel()
            try:
                async with asyncio.timeout(120):
                    if not self.loaded:
                        await self._start()
                    proc = self.proc
                    assert proc and proc.stdin and proc.stdout
                    proc.stdin.write((dumps({"messages": messages, "tools": tools}) + "\n").encode("utf-8"))
                    await proc.stdin.drain()
                    result = json.loads(await proc.stdout.readline())
                if result.get("error"):
                    await self._stop()
                    raise LocalInferenceError({
                        "gpu": "本机需要支持 BF16 的 NVIDIA 显卡和至少 10 GiB 空闲显存。",
                        "adapter": "本机 LoRA 与入选的 replay_ce 权重不一致。",
                        "length": "本机记录模型上下文过长，请新开健康对话，简短描述一项测量。",
                        "format": "本机模型没有输出完整结果，请换个说法。",
                    }.get(result["error"], "无法启动本机 Qwen，请检查权重及独立推理环境。"))
            except asyncio.CancelledError:
                await self._stop()
                raise
            except (OSError, ValueError, TimeoutError, ConnectionError) as exc:
                await self._stop()
                raise LocalInferenceError("本机 Qwen 响应超时或进程不可用。") from exc
            self.idle = asyncio.get_running_loop().call_later(300, lambda: asyncio.create_task(self.close()))
            return result


def parse_action(raw: str, allowed: set[str]) -> ModelReply:
    """Accept a single complete native Qwen tool call with typed, schema-checked arguments."""
    raw = raw.strip()
    invalid = ValueError("本机模型的输出格式不完整，请重新描述这条记录。")
    if not raw:
        raise invalid
    match = re.fullmatch(r"<tool_call>\s*<function=(\w+)>(.*?)</function>\s*</tool_call>", raw, re.S)
    if not match:
        if re.search(r"</?(?:tool|function|parameter|think)|<\|", raw):
            raise invalid
        return ModelReply(raw, None, [], {})
    name, body = match.groups()
    if name not in LOCAL_TOOLS or name not in allowed:
        raise invalid
    schema = HEALTH_SCHEMAS[name]
    body = body.strip()
    args = {}
    while body:
        param = re.match(r"<parameter=(\w+)>([^<>]*)</parameter>\s*", body, re.S)
        if not param:
            raise invalid
        key, value = param.groups()
        if key in args or key not in schema["properties"]:
            raise invalid
        value = value.strip()
        if schema["properties"][key].get("type") in ("number", "integer"):
            value = json.loads(value)
            if type(value) not in (float, int) or not math.isfinite(value):
                raise invalid
        args[key] = value
        body = body[param.end():]
    _validate(args, schema)
    return ModelReply(None, None, [{"id": uid(), "name": name, "arguments": args}], {})


class LocalModel:
    def __init__(self, worker: LocalWorker, today: date, timezone: str):
        self.worker = worker
        self.system = _SYSTEM.format(today=today, tz=timezone)
        self.calls = 0

    async def complete(self, messages, extra_tools, base_tools, **kwargs):
        # The host owns approvals and renders actual write receipts. Never run a second write to improve prose.
        last = messages[-1]
        if last["role"] == "tool" and last["name"] in ("health_log", "health_correct"):
            return ModelReply("请以本机操作结果为准。", None, [], {})
        if last["role"] == "tool" and last["name"] == "health_summary" and not EDIT.search(
                next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")):
            return ModelReply("请查看查询结果。", None, [], {})
        if self.calls >= 2 or not base_tools:
            return ModelReply("本次无法核对，请在指标记录页查看。", None, [], {})
        self.calls += 1
        compact = [{"role": "system", "content": self.system}]
        for m in messages:
            if m["role"] == "system":
                continue
            if m.get("tool_calls"):
                fn = m["tool_calls"][0]["function"]
                args = json.loads(fn["arguments"]) if isinstance(fn["arguments"], str) else fn["arguments"]
                compact.append({"role": "assistant", "tool_calls": [
                    {"type": "function", "function": {"name": fn["name"], "arguments": args}}]})
            elif m["role"] == "tool":
                try:
                    data = json.loads(m["content"])
                    if data.get("record_count") != 1 or len(data["records"]) != 1:
                        return ModelReply("未定位到唯一记录，请在指标记录页选择要更正的一条。", None, [], {})
                    records = [{k: v for k, v in r.items() if k in (
                        "id", "metric", "measured_at", "unit", "context", "value", "systolic", "diastolic"
                    )} for r in data["records"][:4]]
                    view = {"start_date": data["start_date"], "end_date": data["end_date"], "records": records}
                except (ValueError, KeyError, TypeError):
                    return ModelReply("本次未能核对记录，请在指标记录页查看。", None, [], {})
                compact.append({"role": "tool", "name": m["name"], "content": dumps(view)})
            else:
                compact.append({"role": m["role"], "content": m["content"]})
        tools = [t for t in base_tools if t["function"]["name"] in LOCAL_TOOLS]
        result = await self.worker.infer(compact, tools)
        try:
            reply = parse_action(result["text"], {t["function"]["name"] for t in tools})
        except (ValueError, TypeError, OverflowError):
            reply = ModelReply("本机模型的输出无法核对，本轮没有新增操作。", None, [], {})
        n, m = result["input_tokens"], result["output_tokens"]
        reply.usage = {"input_tokens": n, "output_tokens": m, "total_tokens": n + m}
        return reply

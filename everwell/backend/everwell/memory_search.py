from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Sequence
from datetime import date
from typing import Protocol

import httpx

from .database import Database
from .memory_rules import in_window
from .util import loads
from .wiki import scan_knowledge


class EmbeddingAdapter(Protocol):
    @property
    def model_name(self) -> str: ...

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class OpenAIEmbeddingAdapter:
    """Independent OpenAI-compatible embedding endpoint; chat model settings are not reused."""

    def __init__(self, *, base_url: str, api_key: str, model: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model

    async def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model_name, "input": list(texts)},
            )
            response.raise_for_status()
            data = sorted(response.json()["data"], key=lambda item: item["index"])
            if len(data) != len(texts):
                raise ValueError("Embedding response length mismatch")
            return [[float(value) for value in item["embedding"]] for item in data]

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        result: list[list[float]] = []
        for start in range(0, len(texts), 16):
            result.extend(await self._embed(texts[start : start + 16]))
        return result

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([text]))[0]


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    norm_left = math.sqrt(sum(value * value for value in left))
    norm_right = math.sqrt(sum(value * value for value in right))
    if not norm_left or not norm_right:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / (norm_left * norm_right)


class Reranker(Protocol):
    async def score(self, query: str, documents: Sequence[str]) -> list[float]: ...


def _eligible(item: dict, day: str) -> bool:
    # Structured/core preferences already have their own deterministic injector.
    # They must not resurface through FTS or the vector cache.
    meta = item.get("preference") or {}
    return bool(
        item.get("status") == "active" and item.get("review") and not item.get("core_key")
        and not item.get("replaced_by_id") and not any(item.get("risk_flags", {}).values())
        and in_window({**item, **meta}, day)
    )


# Ambiguous messages stay on the machine when an optional second provider is configured.
_LOCAL_ONLY = re.compile(
    r"\d|@|https?://|(?:[a-z]:)?[\\/]|(?:api[_ -]?key|token|password|secret|bearer|sk-|密钥|密码|口令|身份证|电话|邮箱|"
    r"住址|地址|姓名|病历|患者|诊断|处方|过敏|用药|病史|确诊|服药|药量|剂量|药物|测量值|读数|血压是|血糖是|体重是|"
    r"毫米汞柱|毫摩尔|公斤|千克|mmhg|mmol|mg.dl)|[零一二两三四五六七八九十百]{2,}",
    re.I,
)


def remote_safe(text: str) -> bool:
    return not _LOCAL_ONLY.search(text) and not any(scan_knowledge(text).values())


def _document(item: dict) -> str:
    return "\n".join(str(item.get(key) or "") for key in ("title", "summary", "content"))[:12000]


class MemorySearch:
    """Index one catalog. Resolve the workspace and usable set before either ranking or embedding."""

    def __init__(
        self, db: Database, embedding: EmbeddingAdapter | None = None, *,
        workspace: str = "General", reranker: Reranker | None = None,
    ):
        self.db = db
        self.workspace = workspace
        self.embedding = embedding
        self.reranker = reranker
        self.usage: Counter[str] = Counter()

    async def _active(self) -> list[dict]:
        rows = await self.db.fetchall(
            "SELECT data_json FROM memories WHERE status='active' AND json_extract(data_json,'$.workspace')=?",
            (self.workspace,),
        )
        return [loads(row["data_json"], {}) for row in rows]

    async def usable(self, day: str | None = None) -> dict[str, dict]:
        """One current revision per lineage. Temporary overlays require a specific named scope."""
        day = day or date.today().isoformat()
        latest = {}
        for item in await self._active():
            if not _eligible(item, day):
                continue
            key = item.get("lineage_id") or item["id"]
            prior = latest.get(key)
            if not prior or (item["revision"], item["updated_at"]) > (prior["revision"], prior["updated_at"]):
                latest[key] = item
        selected = {}
        for item in latest.values():
            meta = item.get("preference") or {}
            scope = meta.get("scope")
            key = scope if scope and scope != "note" else item["id"]
            priority = (bool(meta.get("through")), item["updated_at"])
            if key not in selected or priority > selected[key][0]:
                selected[key] = (priority, item)
        return {item["id"]: item for _, item in selected.values()}

    async def rebuild(self) -> None:
        async with self.db.connect() as db:
            # Both workspaces share this rebuildable index. Leave other tags intact.
            own = "SELECT id FROM memories WHERE json_extract(data_json,'$.workspace')=?"
            await db.execute("DELETE FROM memories_fts WHERE id IN (" + own + ")", (self.workspace,))
            await db.execute(
                "INSERT INTO memories_fts(id,title,summary,content) SELECT id,json_extract(data_json,'$.title'),"
                "json_extract(data_json,'$.summary'),json_extract(data_json,'$.content') FROM memories "
                "WHERE status='active' AND json_extract(data_json,'$.workspace')=? AND json_extract(data_json,'$.review') IS NOT NULL",
                (self.workspace,),
            )
            await db.execute("DELETE FROM memory_vectors WHERE id NOT IN (SELECT id FROM memories WHERE status='active')")
            await db.commit()

    async def sync(self, memory: dict) -> None:
        if memory.get("workspace") != self.workspace:
            raise ValueError("Wrong memory workspace")
        async with self.db.connect() as db:
            await db.execute("DELETE FROM memories_fts WHERE id=?", (memory["id"],))
            if memory.get("status") == "active" and memory.get("review"):
                await db.execute(
                    "INSERT INTO memories_fts(id,title,summary,content) VALUES(?,?,?,?)",
                    (memory["id"], memory.get("title", ""), memory.get("summary", ""), memory.get("content", "")),
                )
            else:
                await db.execute("DELETE FROM memory_vectors WHERE id=?", (memory["id"],))
            await db.commit()

    async def _lexical(self, query: str, ids: str) -> list[str]:
        parts = re.findall(r"\w+", query.casefold())[:32]
        terms = [word for word in parts if len(word) >= 3][:24]
        # SQLite's trigram tokenizer treats an entire quoted Chinese clause as
        # one phrase. Also search its overlapping trigrams for partial wording.
        for clause in re.findall(r"[\u3400-\u9fff]{4,}", query[:180]):
            terms.extend(clause[i:i+3] for i in range(len(clause) - 2))
        generic = {"我平时", "我喜欢", "我习惯", "我一般", "我通常", "我想问", "我想要", "我希望", "我每次", "的习惯", "是什么", "是怎么",
                   "怎么办", "的时候", "按我喜", "喜欢的", "我经常", "我会把", "一下", "怎么", "什么", "平时", "喜欢", "习惯", "the", "and"}
        terms = [term for term in terms if term not in generic]
        found = []
        if terms:
            match = " OR ".join('"' + term + '"' for term in dict.fromkeys(terms[:96]))
            rows = await self.db.fetchall(
                "SELECT id FROM memories_fts WHERE id IN (SELECT value FROM json_each(?)) "
                "AND memories_fts MATCH ? ORDER BY bm25(memories_fts) LIMIT 30", (ids, match),
            )
            found = [row["id"] for row in rows]
        for word in [w for w in parts if len(w) == 2 and w not in generic][:8]:
            rows = await self.db.fetchall(
                "SELECT id FROM memories_fts WHERE id IN (SELECT value FROM json_each(?)) "
                "AND (instr(lower(title),?) OR instr(lower(summary),?) OR instr(lower(content),?)) LIMIT 30",
                (ids, word, word, word),
            )
            found.extend(r["id"] for r in rows if r["id"] not in found)
        return found

    async def recall(
        self, query: str, *, limit: int = 5, day: str | None = None, local_only: bool = False, allow_rerank: bool = True,
    ) -> list[dict]:
        query = query.strip()[:1600]
        if not query or limit <= 0:
            return []
        day = day or date.today().isoformat()
        eligible = await self.usable(day)
        if not eligible:
            return []
        ids = json.dumps(list(eligible))
        current = query[:512]
        local_only = local_only or len(query) > 256 or len(query.splitlines()) > 1 or not remote_safe(query)
        try:
            lexical = await self._lexical(query, ids)
        except Exception:
            self.usage["fts_fallback"] += 1
            lexical = []
        vector = {}
        local_embedding = getattr(self.embedding, "local", False)
        if self.embedding and (local_embedding or (
            not local_only and all(remote_safe(_document(m)) for m in eligible.values())
        )):
            try:
                await self._ensure_vectors(eligible, ids)
                target = await self.embedding.embed_query(current)
                rows = await self.db.fetchall(
                    "SELECT id,vector_json FROM memory_vectors WHERE model=? AND id IN (SELECT value FROM json_each(?))",
                    (self.embedding.model_name, ids),
                )
                vector = {r["id"]: _cosine(target, json.loads(r["vector_json"])) for r in rows}
                self.usage["vector_queries"] += 1
            except Exception:
                self.usage["vector_fallback"] += 1
        # A permissive vector pool is useful for the second stage. When that
        # stage is absent or down, keep only stronger local matches.
        ranked = [key for key in sorted(vector, key=vector.get, reverse=True)[:30] if vector[key] >= 0.25]
        scores = Counter()
        for channel in (lexical, ranked):
            for position, key in enumerate(channel, 1):
                scores[key] += 1.0 / (60 + position)
        if not scores:
            return []
        ordered = [key for key, _ in scores.most_common()]
        threshold = getattr(self.embedding, "min_similarity", 0.25)
        selected = [key for key in ordered if key in lexical or vector.get(key, 0) >= threshold]
        pool = ordered[:8]
        # These fields may themselves repeat the user's words. Use this
        # optional channel only with a per-workspace opt-in and safe inputs.
        documents = [eligible[key]["title"] + "\n" + eligible[key]["summary"] for key in pool]
        if (self.reranker and allow_rerank and not local_only
                and all(len(doc) <= 500 and remote_safe(doc) for doc in documents)):
            fresh = await self.usable(day)
            if any(k not in fresh or _document(fresh[k]) != _document(eligible[k]) for k in pool):
                return []
            self.usage["attempted"] += 1
            try:
                values = await asyncio.wait_for(self.reranker.score(current, documents), timeout=4)
                if len(values) != len(pool) or not all(math.isfinite(v) and 0 <= v <= 1 for v in values):
                    raise ValueError("Incomplete reranking")
                pairs = sorted(zip(pool, values, strict=True), key=lambda pair: -pair[1])
                floor = max(0.01, pairs[0][1] * 0.30)
                selected = [key for key, value in pairs if value >= floor]
                self.usage["succeeded"] += 1
                if not selected:
                    self.usage["abstained"] += 1
            except Exception:
                self.usage["fallback"] += 1
        if not selected:
            return []
        # The user may have disabled/replaced a note during model I/O.
        fresh = await self.usable(day)
        return [fresh[k] for k in selected if k in fresh and _document(fresh[k]) == _document(eligible[k])][:limit]

    async def _ensure_vectors(self, eligible: dict[str, dict], ids: str) -> None:
        assert self.embedding is not None
        stored = {
            r["id"]: r["content_hash"] for r in await self.db.fetchall(
                "SELECT id,content_hash FROM memory_vectors WHERE model=? AND id IN (SELECT value FROM json_each(?))",
                (self.embedding.model_name, ids),
            )
        }
        pending = []
        for key, memory in eligible.items():
            text = _document(memory)
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if stored.get(key) != digest:
                pending.append((key, text, digest))
        for start in range(0, len(pending), 16):
            batch = pending[start:start + 16]
            vectors = await self.embedding.embed_documents([item[1] for item in batch])
            async with self.db.connect() as db:
                for (key, _, digest), vec in zip(batch, vectors, strict=True):
                    if not vec or not all(math.isfinite(v) for v in vec):
                        raise ValueError("Invalid embedding")
                    await db.execute(
                        "INSERT OR REPLACE INTO memory_vectors(id,model,content_hash,vector_json) "
                        "SELECT id,?,?,? FROM memories WHERE id=? AND status='active' AND json_extract(data_json,'$.workspace')=?",
                        (self.embedding.model_name, digest, json.dumps(vec), key, self.workspace),
                    )
                await db.commit()
                self.usage["embedded"] += len(batch)

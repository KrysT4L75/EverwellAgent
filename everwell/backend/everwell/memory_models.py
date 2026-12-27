"""Optional local recall and remote re-ranking. No chat model credentials are reused."""
from __future__ import annotations

import asyncio
import hashlib
import math
import os
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
from dotenv import dotenv_values

if TYPE_CHECKING:
    from .config import Settings


REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
BGE_FILES = {
    "onnx/model_quantized.onnx": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
}


def verified(file: Path, digest: str) -> bool:
    if not file.is_file():
        return False
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


class LocalBGE:
    """CPU-only ONNX, loaded once per application and shared by both workspaces."""

    model_name = "Xenova/bge-small-zh-v1.5:75c43b0:int8:cls"
    min_similarity = 0.54
    local = True

    def __init__(self, directory: Path):
        self.directory = directory
        self._lock = threading.Lock()
        self._session = None

    def _encode(self, texts: Sequence[str]) -> list[list[float]]:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        with self._lock:
            if self._session is None:
                if not all(verified(self.directory / Path(k).name, digest) for k, digest in BGE_FILES.items()):
                    raise ValueError("Local BGE missing or failed validation")
                tokenizer = Tokenizer.from_file(str(self.directory / "tokenizer.json"))
                tokenizer.enable_truncation(max_length=512)
                options = ort.SessionOptions()
                options.intra_op_num_threads = 3
                options.inter_op_num_threads = 1
                self._session = ort.InferenceSession(
                    str(self.directory / "model_quantized.onnx"), sess_options=options, providers=["CPUExecutionProvider"],
                )
                self._tokenizer = tokenizer
            result = []
            for text in texts:
                item = self._tokenizer.encode(text)
                inputs = {
                    "input_ids": np.asarray([item.ids], dtype=np.int64),
                    "attention_mask": np.asarray([item.attention_mask], dtype=np.int64),
                    "token_type_ids": np.asarray([item.type_ids], dtype=np.int64),
                }
                vec = self._session.run(None, inputs)[0][0, 0]
                result.append((vec / np.linalg.norm(vec)).tolist())
            return result

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._encode, texts)

    async def embed_query(self, text: str) -> list[float]:
        return (await self.embed_documents(["为这个句子生成表示以用于检索相关文章：" + text]))[0]


class BGEReranker:
    """SiliconFlow /v1/rerank, compatible with MindBridge's RERANKER_* config."""

    def __init__(self, *, api_key: str, url: str, model: str, timeout: float = 3.0):
        self._key = api_key
        self.url = url
        self.model = model
        self.timeout = timeout

    async def score(self, query: str, documents: Sequence[str]) -> list[float]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                self.url, headers={"Authorization": f"Bearer {self._key}"},
                json={"model": self.model, "query": query, "documents": list(documents),
                      "top_n": len(documents), "return_documents": False},
            )
            response.raise_for_status()
            entries = response.json()["results"]
        scores = {}
        for entry in entries:
            index = entry["index"]
            value = float(entry.get("relevance_score", entry.get("score")))
            if type(index) is not int or not 0 <= index < len(documents) or index in scores or not math.isfinite(value):
                raise ValueError("Invalid reranker response")
            scores[index] = value
        if len(scores) != len(documents):
            raise ValueError("Incomplete reranker response")
        return [scores[i] for i in range(len(documents))]


def configured_reranker(settings: Settings) -> BGEReranker | None:
    if settings.model_demo or not settings.memory_reranker_enabled:
        return None
    # Read the named config only. Never load unrelated keys into the environment,
    # and never combine credentials from one file with an endpoint from another.
    path = settings.memory_reranker_env
    try:
        source = dotenv_values(path, interpolate=False) if path else os.environ
    except (OSError, UnicodeError):
        return None
    if source.get("RERANKER_PROVIDER", "api") != "api":
        return None
    key = (source.get("RERANKER_API_KEY") or "").strip()
    url = (source.get("RERANKER_BASE_URL") or "https://api.siliconflow.cn/v1/rerank").strip()
    model = (source.get("RERANKER_MODEL") or "BAAI/bge-reranker-v2-m3").strip()
    if not key or url.rstrip("/") != "https://api.siliconflow.cn/v1/rerank":
        return None
    return BGEReranker(api_key=key, url=url, model=model)

"""Install the pinned, optional local retrieval encoder. No user data or credentials are needed."""
from __future__ import annotations

import argparse
import asyncio
import math
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from everwell.memory_models import BGE_FILES, REVISION, LocalBGE, verified  # noqa: E402

DEST = BACKEND / "runtime" / "bge-small-zh-v1.5"
BASE = f"https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/{REVISION}"


def install(check: bool) -> None:
    for key, digest in BGE_FILES.items():
        path = DEST / Path(key).name
        if verified(path, digest):
            print(f"OK  {path.name}")
            continue
        if check:
            raise SystemExit(f"{path.name} 缺失或校验不符。去掉 --check 可重新下载。")
        DEST.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=DEST, delete=False) as handle:
            tmp = Path(handle.name)
        try:
            with httpx.stream("GET", f"{BASE}/{key}", follow_redirects=True, timeout=60) as response:
                response.raise_for_status()
                with tmp.open("wb") as output:
                    for block in response.iter_bytes():
                        output.write(block)
            if not verified(tmp, digest):
                raise SystemExit(f"{path.name} 校验不符，未安装。")
            tmp.replace(path)
            print(f"OK  {path.name}")
        except httpx.HTTPError as exc:
            raise SystemExit(f"无法下载 {path.name}，请检查网络。{type(exc).__name__}") from None
        finally:
            tmp.unlink(missing_ok=True)
    try:
        vector = asyncio.run(LocalBGE(DEST).embed_query("请用折线图展示变化"))
    except ImportError:
        raise SystemExit("请先安装 backend/requirements-memory.txt。") from None
    if len(vector) != 512 or not math.isclose(sum(v*v for v in vector), 1.0, abs_tol=1e-4):
        raise SystemExit("向量自检失败。")
    print("本机 CPU 推理正常，向量维度为 512。设置 EVERWELL_LOCAL_BGE=1 后重启应用即可。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="只在本机校验文件并试算向量，禁止下载")
    install(parser.parse_args().check)

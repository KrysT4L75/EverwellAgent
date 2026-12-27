"""Replay fictitious notes in a temporary shared catalog. Network only with --rerank."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from everwell.config import Settings  # noqa: E402
from everwell.database import Database  # noqa: E402
from everwell.memory import MemoryService  # noqa: E402
from everwell.memory_models import LocalBGE, configured_reranker  # noqa: E402
from everwell.memory_search import MemorySearch  # noqa: E402

# title, confirmed text, paraphrase, literal keyword
CASES = [
    ("复诊问题排序", "复诊前把想问医生的问题按重要性排好。", "明天去医院见大夫，我想问的那些事该怎么排先后？", "复诊问题"),
    ("每周趋势展示", "看一周的数据时，我喜欢把每天的变化画成折线图。", "上周的数据按我喜欢的方式展示一下。", "折线图"),
    ("夜班日记录安排", "遇到夜班，我一般下班回家后再把饮食补齐。", "今晚通宵值班，吃过的东西什么时候再记比较方便？", "夜班"),
    ("聚餐时的记录方式", "和朋友在外面吃饭时，我习惯先拍照片，回家再补文字。", "出去聚会来不及填吃了什么，照我的老办法怎么弄？", "拍照片"),
    ("家庭作息与血压记录", "等孩子睡着了，我才有空整理血压。", "晚上把娃哄睡之后，我一般做哪项记录？", "孩子睡着"),
    ("讲解专业术语", "碰到陌生缩写时，我想先看到中文全称，再看解释。", "报告里好多英文字母，按我喜欢的顺序给我讲讲吧。", "中文全称"),
    ("散步备选地点", "碰上下雨天，我喜欢去商场里散步。", "外面下大雨，照我的习惯可以去哪走走？", "商场"),
    ("就诊资料归档", "每次看完医生，我会把检查单按医院分文件夹保存。", "这次看病拿回来的报告我一般怎么归类？", "文件夹"),
]
NEW = [
    ("就诊资料归档", "上回门诊拿的一摞化验单，我平常放在哪儿？"),
    ("夜班日记录安排", "值了一整晚班，什么时候补上吃的东西？"),
    ("讲解专业术语", "那些缩写看不懂，请按我的习惯解释。"),
    ("复诊问题排序", "下次见医生之前，我应该如何整理疑问？"),
    ("散步备选地点", "假如今天下雨了，我一般在哪儿遛弯？"),
    ("每周趋势展示", "我喜欢用哪一种图看最近七天的变化？"),
    (None, "我平时用什么牌子的手机？"),
    (None, "我喜欢喝咖啡还是喝茶？"),
    (None, "谁会陪我去看医生？"),
    (None, "我通常是几点起床？"),
]


async def replay(rerank: bool, output: Path | None) -> None:
    with tempfile.TemporaryDirectory(prefix="everwell-memory-") as tmp:
        root = Path(tmp)
        db = Database(root / "memory-index.sqlite")
        general = Database(root / "general" / "demo.db")
        care = Database(root / "care" / "demo.db")
        await general.initialize()
        await care.initialize()
        embedding = LocalBGE(BACKEND / "runtime" / "bge-small-zh-v1.5")
        await embedding.embed_query("启动检查")
        ranker = configured_reranker(Settings()) if rerank else None
        if rerank and not ranker:
            raise SystemExit("请先配置 EVERWELL_MEMORY_RERANK 和 RERANKER_API_KEY 或 EVERWELL_RERANKER_ENV。")
        space = "ChronicalCare"
        memory = MemoryService(care, workspace=space, catalog=db)
        other = MemoryService(general, workspace="General", catalog=db)
        await other.initialize()
        await memory.initialize()
        decoy = await other.create(title="仅通用区", summary="复诊问题与折线图", content="复诊问题")
        await other.confirm(decoy["id"], decoy["revision"])
        await memory.create(title="未确认", summary="复诊问题与折线图", content="复诊问题")
        for title, note, *_ in CASES:
            row = await memory.create(title=title, content=note, summary=note)
            await memory.confirm(row["id"], row["revision"])
        engines = {
            "fts": MemorySearch(db, workspace=space),
            "hybrid": MemorySearch(db, embedding, workspace=space),
        }
        if rerank:
            engines["rerank"] = MemorySearch(db, embedding, workspace=space, reranker=ranker)
        groups = {
            "paraphrase": [(x[0], x[2]) for x in CASES],
            "keyword": [(x[0], x[3]) for x in CASES],
            "no_answer": [(None, "我喜欢听什么音乐？"), (None, "我平时怎么去上班？")],
            "new_questions": NEW[:6],
            "new_no_answer": NEW[6:],
        }
        results = []
        for group, examples in groups.items():
            correct = dict.fromkeys(engines, 0)
            for expected, query in examples:
                row = {"group": group, "query": query, "expected": expected}
                for name, search in engines.items():
                    hits = await search.recall(query, limit=3)
                    if any(m["workspace"] != space or m["status"] != "active" for m in hits):
                        raise AssertionError("不可用记忆进入排序")
                    row[name] = [m["title"] for m in hits]
                    correct[name] += int((hits[0]["title"] if hits else None) == expected)
                results.append(row)
            print(group, len(examples), correct, flush=True)
        usage = {name: dict(search.usage) for name, search in engines.items()}
        print("usage", usage)
        class Unavailable:
            async def score(self, query, documents):
                raise TimeoutError("offline replay")

        offline = MemorySearch(db, embedding, workspace=space, reranker=Unavailable())
        hits = await offline.recall("复诊问题")
        if not hits or hits[0]["title"] != CASES[0][0] or offline.usage["fallback"] != 1:
            raise SystemExit("模拟服务异常时未正确回到本地结果")
        print("模拟重排中断后保留本地结果，跨区干扰项和未确认候选均未命中。")
        if output:
            output.write_text(json.dumps({"results": results, "usage": usage}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if rerank and (usage["rerank"].get("succeeded") != len(results) or usage["rerank"].get("fallback")):
            raise SystemExit("重排没有全部成功，请检查接口与返回状态。")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--rerank", action="store_true", help="仅发送测试脚本里的虚构问题与候选摘要给配置的重排服务")
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    asyncio.run(replay(args.rerank, args.output))

"""Start the existing KoreAgent Host on loopback with its bundled, same-origin UI."""
from __future__ import annotations

import argparse
import asyncio
import os
import socket
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"


async def serve(args) -> None:
    import uvicorn
    from kore_next.application import Application
    from kore_next.care_knowledge import list_sources
    from kore_next.config import Settings
    from kore_next.server import create_app

    web = ROOT / "desktop/dist"
    if not (web / "index.html").is_file():
        raise SystemExit("缺少本地界面。请完整解压本机版，或先在 desktop 目录运行 npm run build。")
    if args.check:
        from kore_next.care import MODEL
        from kore_next.care_knowledge import guideline_search

        for skill in ("chronic-care", "visit-review"):
            if not (ROOT / f"backend/kore_next/skills/{skill}/SKILL.md").is_file():
                raise SystemExit(f"缺少内置技能 {skill}")
        if not guideline_search("在家怎么测血压")["results"]:
            raise SystemExit("未能加载内置资料")
        print(f"本机组件可用 · {MODEL} · {len(list_sources())} 个资料来源")
        return
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((HOST, args.port))
            sock.listen(128)
        except OSError as exc:
            raise SystemExit(f"无法使用本机端口 {args.port}，请确认是否已启动。") from exc
        port = sock.getsockname()[1]
        url = f"http://{HOST}:{port}"
        settings = Settings(host=HOST, port=port, allowed_origins=(url, f"http://localhost:{port}"), web_dir=web)
        server = uvicorn.Server(uvicorn.Config(create_app(Application(settings)), host=HOST, port=port, access_log=False))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started and not task.done():
            await asyncio.sleep(0.05)
        if server.started:
            print(f"\n慢病管理已启动　{url}\n请保持本机服务运行。在此窗口按 Control + C 可退出。\n", flush=True)
            if not args.no_browser:
                await asyncio.to_thread(webbrowser.open, url)
        await task


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="仅检查软件和资料，不打开档案")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("无效的端口")
    os.umask(0o077)
    data = Path.home() / ".koreagent-next"
    os.environ.setdefault("KORENEXT_DATA_DIR", str(data))
    os.environ.setdefault("KORENEXT_WORKSPACE_DIR", str(data / "workspace"))
    os.environ.setdefault("KORENEXT_USER_SKILLS_DIR", str(data / "skills"))
    sys.path.insert(0, str(ROOT / "backend"))
    try:
        asyncio.run(serve(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

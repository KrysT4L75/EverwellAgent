"""Start Everwell on the local loopback interface."""
from __future__ import annotations

import argparse
import asyncio
import os
import socket
import sys
import tempfile
import webbrowser
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"


async def serve(args, demo_dir: Path | None = None) -> None:
    import uvicorn

    from everwell.application import Application
    from everwell.care import BASE_URL, MODEL
    from everwell.care_knowledge import list_sources
    from everwell.config import Settings
    from everwell.server import create_app

    if args.port is None:
        args.port = 0 if args.model_demo else Settings.port
    if not 0 <= args.port <= 65535:
        raise SystemExit("无效的端口")
    web = ROOT / "desktop/dist"
    if not (web / "index.html").is_file():
        raise SystemExit("缺少本地界面，请从仓库根目录运行 ./start.command。")
    if args.check:
        from everwell.care_knowledge import guideline_search

        for skill in ("chronic-care", "visit-review"):
            if not (ROOT / f"backend/everwell/skills/{skill}/SKILL.md").is_file():
                raise SystemExit(f"缺少内置技能 {skill}")
        if not guideline_search("在家怎么测血压")["results"]:
            raise SystemExit("未能加载内置资料")
        print(f"本机组件可用 · {MODEL} · {len(list_sources())} 个资料来源")
        return
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        # Windows SO_REUSEADDR can take over an already running local service.
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR)
        sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        try:
            sock.bind((HOST, args.port))
            sock.listen(128)
        except OSError as exc:
            raise SystemExit(f"无法使用本机端口 {args.port}，请确认是否已启动。") from exc
        port = sock.getsockname()[1]
        url = f"http://{HOST}:{port}"
        settings = Settings(host=HOST, port=port, allowed_origins=(url, f"http://localhost:{port}"), web_dir=web)
        if demo_dir is not None:
            settings = replace(settings, model_demo=True, data_dir=demo_dir, workspace_dir=demo_dir / "workspace",
                               user_skills_dir=demo_dir / "skills", computer_enabled=False,
                               memory_embedding_api_key="", memory_embedding_model="")
        # Read the existing backend .env before choosing defaults for a fresh install.
        if not any(os.getenv("KORENEXT_" + key) for key in ("PROVIDER", "BASE_URL", "API_KEY", "MODEL", "OPENAI_API_KEY")):
            settings = replace(settings, provider="deepseek", model=MODEL, base_url=BASE_URL)
        server = uvicorn.Server(uvicorn.Config(create_app(Application(settings)), host=HOST, port=port, access_log=False))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started and not task.done():
            await asyncio.sleep(0.05)
        if server.started:
            if demo_dir is not None:
                url += "/?workspace=care&engine=qwen"
                print("演示档案 · 请只用模拟数据。正常退出本机服务后清空演示记录。")
            enter_to_exit = demo_dir is not None and sys.platform == "win32" and sys.stdin.isatty()
            exit_hint = "演示结束后在此窗口按回车，关闭服务并清空演示档案。" if enter_to_exit else "在此窗口按 Control + C 可退出。"
            print(f"\nEverwell 已启动　{url}\n请保持本机服务运行。{exit_hint}\n", flush=True)
            if not args.no_browser:
                await asyncio.to_thread(webbrowser.open, url)
            if enter_to_exit:
                # Let Uvicorn release GPU and SQLite handles before Windows closes the console.
                import msvcrt

                while not task.done() and not server.should_exit:
                    if msvcrt.kbhit() and msvcrt.getwch() == "\r":
                        server.should_exit = True
                    await asyncio.sleep(0.2)
        await task


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="仅检查软件和资料，不打开档案")
    parser.add_argument("--computer", action="store_true", help="启动 macOS 电脑辅助程序，仍需系统权限与操作审批")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--model-demo", action="store_true", help="使用临时演示档案和空闲端口，打开本机测量模型")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    os.umask(0o077)
    sys.path.insert(0, str(ROOT / "backend"))
    if args.computer:
        os.environ["KORENEXT_COMPUTER_ENABLED"] = "true"
    try:
        if args.model_demo:
            with tempfile.TemporaryDirectory(prefix="everwell-v03-demo-") as tmp:
                asyncio.run(serve(args, Path(tmp)))
        else:
            asyncio.run(serve(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

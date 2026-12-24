"""Package a self-contained local copy from a clean, tested CPython 3.12 Apple Silicon environment."""
from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from importlib.metadata import distribution
from pathlib import Path

from package_for_docker import scan

ROOT = Path(__file__).resolve().parents[1]
NAME = "EverwellAgent"
# Only the runtime libraries in the tested environment. Never copy an entire virtual environment.
REQUIRED = """
aiosqlite annotated-doc annotated-types anyio certifi click croniter fastapi h11 httpcore httptools httpx idna
opentelemetry-api packaging pydantic pydantic_core python-dateutil python-dotenv pytz pyyaml starlette
typing-inspection typing_extensions tzdata uvicorn uvloop watchfiles websockets
""".split()


def copy(src: Path, dst: Path) -> None:
    if src.is_symlink() or not src.is_file() or ".." in dst.parts:
        raise ValueError(f"Expected a regular file {src.name}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    dst.chmod(0o755 if src.stat().st_mode & 0o111 else 0o644)


def runtime(out: Path) -> None:
    if (sys.platform, platform.machine(), sys.version_info[:2]) != ("darwin", "arm64", (3, 12)):
        raise RuntimeError("Requires an Apple Silicon build of portable CPython 3.12")
    base = Path(sys.base_prefix)
    python = base / "bin/python3.12"
    copy(python, out / "bin/python3.12")
    std = Path("lib/python3.12")
    # The uv standalone build links the interpreter statically. Keep the stdlib and its licence.
    for path in sorted((base / std).rglob("*")):
        if not path.is_file() or {"site-packages", "__pycache__", "test", "tests", "idlelib", "ensurepip", "tkinter"} & set(path.parts):
            continue
        if path.name.startswith(("_tkinter.", "config-")) or path.suffix in {".pyc", ".pyo"}:
            continue
        target = out / path.relative_to(base)
        copy(path, target)
        if path.name.startswith("_sysconfigdata_") and path.suffix == ".py":
            # uv sets this to the installer's home. Resolve it relative to the bundled interpreter instead.
            code = target.read_text(encoding="utf-8").replace(str(base), "@EVERWELL_RUNTIME@")
            code += (
                "\nimport sys as _sys\n"
                "build_time_vars = {k: v.replace('@EVERWELL_RUNTIME@', _sys.base_prefix) if isinstance(v, str) else v\n"
                "                   for k, v in build_time_vars.items()}\n"
            )
            target.write_text(code, encoding="utf-8")
    deps = out / std / "site-packages"
    versions = {}
    for name in REQUIRED:
        dist = distribution(name)
        versions[name] = dist.version
        for record in dist.files or []:
            if record.is_absolute() or {"..", "__pycache__", ".agents"} & set(record.parts):
                continue
            if record.name in {"direct_url.json", "uv_cache.json", "uv_build.json", "uv_refs.json"} or record.suffix == ".pyc":
                continue
            copy(Path(dist.locate_file(record)), deps / record)
    (out / "versions.json").write_text(json.dumps(versions, indent=2) + "\n", encoding="utf-8")


def web_assets(desktop: Path, out: Path) -> None:
    dist = desktop / "dist"
    if not (dist / "index.html").is_file() or not any(
        b"medication.list" in path.read_bytes() for path in (dist / "assets").glob("*.js")
    ):
        raise ValueError("先在 desktop 目录构建慢病管理界面")
    for file in dist.rglob("*"):
        if file.is_file() and file.suffix in (".html", ".js", ".css", ".svg", ".woff2"):
            copy(file, out / "desktop" / file.relative_to(desktop))
    lock = json.loads((desktop / "package-lock.json").read_text(encoding="utf-8"))
    licences = []
    for name, info in lock["packages"].items():
        if name and not info.get("dev"):
            folder = desktop / name
            license_paths = sorted(f for f in folder.glob("*") if re.match(r"(license|licence|notice)\b", f.name, re.I) and f.is_file())
            licences.append(f"\n{name.removeprefix('node_modules/')} {info['version']} {info.get('license', '')}")
            licences.extend(file.read_text(encoding="utf-8", errors="replace") for file in license_paths)
    (out / "desktop/THIRD-PARTY-NOTICES.txt").write_text("\n".join(licences), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desktop", type=Path, default=ROOT / "desktop")
    parser.add_argument("--helper", type=Path, default=ROOT / "native/macos-computer-helper/.build/release/koreagent-next-computer-helper")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    package = ROOT / "backend/kore_next"
    sources = [
        ROOT / "启动慢病管理.command", ROOT / "scripts/start_local.py", ROOT / "backend/requirements.txt",
        *package.rglob("*.py"), *(package / "skills").glob("*/SKILL.md"),
    ]
    scan(sources)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="kore-release-") as work:
        out = Path(work) / NAME
        for file in sources:
            copy(file, out / file.relative_to(ROOT))
        for src, name in [("验证/医学资料来源.md", "医学资料来源.md"), ("慢病管理使用说明.md", "使用说明.md")]:
            copy(ROOT.parent / src, out / name)
        if not args.helper.is_file() or not args.helper.stat().st_mode & 0o111:
            raise ValueError("请先构建原版 macOS 电脑辅助程序，或用 --helper 指定其路径")
        helper = out / "native/macos-computer-helper/.build/release/koreagent-next-computer-helper"
        copy(args.helper, helper)
        # Strip the linker's local object paths from the packaged copy, then restore the arm64 ad-hoc signature.
        subprocess.run(["/usr/bin/strip", "-S", str(helper)], check=True)
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(helper)], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", str(helper)], check=True)
        web_assets(args.desktop, out)
        runtime(out / "runtime")
        home = str(Path.home()).encode()
        roots = [home, str(Path(sys.base_prefix).expanduser().resolve()).encode()]
        roots += [str(path).encode() for path in Path(sys.base_prefix).parents if path.parent == Path("/Users")]
        private = re.compile(rb"(?<![a-zA-Z0-9])(?:sk-[a-zA-Z0-9_-]{20,}|github_pat_[a-zA-Z0-9_]{25,}|gh[porsua]_[a-zA-Z0-9]{25,})")
        for path in out.rglob("*"):
            if not path.is_file():
                continue
            content = path.read_bytes()
            if private.search(content) or any(len(root) > 5 and root in content for root in roots):
                raise ValueError(f"Possible private data in {path.relative_to(out)}")
        with zipfile.ZipFile(args.output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            for file in sorted(out.rglob("*")):
                if file.is_file():
                    bundle.write(file, file.relative_to(work))
        print(f"{args.output.name}　{args.output.stat().st_size / 1024**2:.1f} MiB")


if __name__ == "__main__":
    main()

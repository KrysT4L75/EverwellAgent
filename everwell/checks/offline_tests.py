"""Run the Host tests in an empty home, without accessing the real macOS keychain."""
from __future__ import annotations

import os
import subprocess
import sys
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import dotenv
import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"


def main() -> int:
    vault: dict[tuple[str, str], str] = {}
    native = subprocess.run

    def isolated(args, *positional, **kwargs):
        # Windows may assign new repositories to Administrators rather than the invoking user.
        if os.name == "nt" and isinstance(args, list) and args[:1] == ["git"] and kwargs.get("cwd"):
            repo = Path(kwargs["cwd"]).resolve()
            if repo.is_relative_to(Path(tmp).resolve()):
                args = ["git", "-c", f"safe.directory={repo.as_posix()}", *args[1:]]
        if not isinstance(args, list) or not args or args[0] != "/usr/bin/security":
            return native(args, *positional, **kwargs)
        item = (args[args.index("-s") + 1], args[args.index("-a") + 1])
        if args[1] == "add-generic-password":
            vault[item] = args[args.index("-w") + 1]
            return subprocess.CompletedProcess(args, 0, b"", b"")
        if args[1] == "find-generic-password":
            return subprocess.CompletedProcess(args, 0 if item in vault else 44, vault.get(item, ""), "")
        raise AssertionError("unexpected keychain access in tests")

    sys.dont_write_bytecode = True
    sys.path.insert(0, str(BACKEND))
    with TemporaryDirectory(prefix="everwell-tests-") as tmp, chdir(BACKEND):
        env = {
            "HOME": tmp, "USERPROFILE": tmp, "TMPDIR": tmp, "TEMP": tmp, "TMP": tmp,
            "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHON_DOTENV_DISABLED": "1",
            "EVERWELL_V03_DATA_DIR": str(Path(tmp) / "data"), "EVERWELL_V03_WORKSPACE_DIR": str(Path(tmp) / "workspace"),
            "EVERWELL_V03_USER_SKILLS_DIR": str(Path(tmp) / "skills"),
        }
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(dotenv, "load_dotenv", return_value=False),
            patch.object(subprocess, "run", isolated),
        ):
            return pytest.main(["-q", "-p", "no:cacheprovider", "--tb=short", "-ra", "--basetemp", str(Path(tmp) / "tests"), *sys.argv[1:]])


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml

from .database import Database
from .util import dumps, loads

_SAFE_ID = re.compile(r"^[0-9a-f]{32}$")


class MemoryMarkdownStore:
    """Markdown is the durable record; SQLite is a rebuildable application projection."""

    def __init__(self, db: Database, directory: Path | None = None, *,
                 catalog: Database | None = None, workspace: str = "General"):
        self.catalog = catalog or db
        self.workspace = workspace
        self.db = db
        self.directory = directory or db.path.parent / "memory"

    def path(self, memory_id: str) -> Path:
        if not _SAFE_ID.fullmatch(memory_id):
            raise ValueError("invalid memory id")
        return self.directory / f"{memory_id}.md"

    def read(self, path: Path) -> dict[str, Any]:
        if path.is_symlink() or path.stat().st_size > 512_000:
            raise ValueError("unsafe memory file")
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---\n") or "\n---\n" not in text[4:]:
            raise ValueError("invalid memory front matter")
        header, content = text[4:].split("\n---\n", 1)
        metadata = yaml.safe_load(header)
        if not isinstance(metadata, dict) or metadata.get("id") != path.stem:
            raise ValueError("memory metadata id mismatch")
        metadata["content"] = content.rstrip("\n")
        return metadata

    def write(self, memory: dict[str, Any]) -> None:
        target = self.path(memory["id"])
        metadata = {key: value for key, value in memory.items() if key != "content"}
        rendered = "---\n" + yaml.safe_dump(metadata, allow_unicode=True, sort_keys=True) + "---\n" + str(memory.get("content") or "") + "\n"
        self._atomic_write(target, rendered)

    def _atomic_write(self, target: Path, rendered: str) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        encoded = rendered.encode("utf-8")
        if len(encoded) > 512_000:
            raise ValueError("memory file too large")
        temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        try:
            temporary.write_bytes(encoded)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def write_core(self, entries: dict[str, Any]) -> None:
        header = yaml.safe_dump({"entries": entries, "workspace": self.workspace}, allow_unicode=True, sort_keys=True)
        body = "\n".join(
            f"- **{key}**: {value.get('value', '')}" for key, value in sorted(entries.items()) if isinstance(value, dict)
        )
        self._atomic_write(self.directory / "CORE.md", f"---\n{header}---\n# Core Memory\n\n{body}\n")

    async def reconcile_core(self) -> None:
        target = self.directory / "CORE.md"
        if target.exists():
            if target.is_symlink() or target.stat().st_size > 512_000:
                raise ValueError("unsafe core memory file")
            text = target.read_text(encoding="utf-8")
            if not text.startswith("---\n") or "\n---\n" not in text[4:]:
                raise ValueError("invalid core memory front matter")
            header = text[4:].split("\n---\n", 1)[0]
            metadata = yaml.safe_load(header)
            if not isinstance(metadata, dict) or not isinstance(metadata.get("entries"), dict):
                raise ValueError("invalid core memory entries")
            if metadata.get("workspace", self.workspace) != self.workspace:
                return
            await self.db.set_json("core_memory_entries", metadata["entries"])
            if "workspace" not in metadata:
                self.write_core(metadata["entries"])
        else:
            raw = await self.db.get_json("core_memory_entries", {})
            self.write_core(raw if isinstance(raw, dict) else {})

    async def reconcile(self) -> None:
        """Import existing files; export legacy SQLite rows that lack a file."""
        self.directory.mkdir(parents=True, exist_ok=True)
        # Older local databases and Markdown have no tag. Only the owning directory
        # may assign it. Never re-label a file brought from another workspace.
        if self.catalog is not self.db:
            for row in await self.db.fetchall("SELECT data_json FROM memories"):
                legacy = loads(row["data_json"], {})
                if (legacy.get("workspace", self.workspace) == self.workspace
                        and not self.path(legacy["id"]).exists()
                        and not await self.catalog.fetchone("SELECT 1 FROM memories WHERE id=?", (legacy["id"],))):
                    self.write({**legacy, "workspace": self.workspace})
        imported: set[str] = set()
        for path in sorted(self.directory.glob("*.md")):
            if not _SAFE_ID.fullmatch(path.stem):
                continue
            memory = self.read(path)
            if memory.get("workspace", self.workspace) != self.workspace:
                continue
            existing = await self.catalog.fetchone("SELECT data_json,updated_at FROM memories WHERE id=?", (memory["id"],))
            if existing and loads(existing["data_json"], {}).get("workspace", self.workspace) != self.workspace:
                continue
            imported.add(memory["id"])
            if "workspace" not in memory:
                memory["workspace"] = self.workspace
                self.write(memory)
            if existing:
                previous = loads(existing["data_json"], {})
                if previous.get("access_count", 0) > memory.get("access_count", 0):
                    memory.update(access_count=previous["access_count"], last_accessed_at=previous["last_accessed_at"])
                    self.write(memory)
            if existing and existing["updated_at"] > str(memory["updated_at"]):
                # Recover an interrupted SQLite-then-file write during an approval.
                self.write(loads(existing["data_json"], {}))
                continue
            await self.catalog.execute(
                "INSERT INTO memories(id,data_json,status,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET data_json=excluded.data_json,status=excluded.status,updated_at=excluded.updated_at",
                (memory["id"], dumps(memory), memory["status"], memory["updated_at"]),
            )
        rows = await self.catalog.fetchall(
            "SELECT data_json FROM memories WHERE json_extract(data_json,'$.workspace')=?", (self.workspace,),
        )
        for row in rows:
            memory = loads(row["data_json"], {})
            if memory.get("id") not in imported:
                self.write(memory)
        await self.reconcile_core()

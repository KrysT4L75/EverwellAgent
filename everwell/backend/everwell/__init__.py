"""Everwell local assistant."""

from pathlib import Path

__version__ = "0.1.0"


def data_directory(parent: Path) -> Path:
    """Existing installations keep their original location without moving files."""
    current = parent / ".everwell"
    previous = parent / ".koreagent-next"
    return previous if previous.is_dir() and not current.exists() else current

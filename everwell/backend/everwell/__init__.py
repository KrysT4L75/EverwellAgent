"""Everwell local assistant."""

from pathlib import Path

__version__ = "0.3.0"


def data_directory(parent: Path) -> Path:
    """Keep 0.3 independent even when an older installation is present."""
    return parent / ".everwell-v0.3.0"

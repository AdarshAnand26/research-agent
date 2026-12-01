"""Pytest configuration ensuring sys.path and isolated test cache directory."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.cache import configure_cache


@pytest.fixture(autouse=True)
def _isolate_disk_cache(tmp_path):
    """Isolate disk cache and model_quota.json per test to avoid reading live .cache/ state."""
    configure_cache(enabled=False, cache_dir=tmp_path / "cache")
    yield
    configure_cache(enabled=False, cache_dir=tmp_path / "cache")

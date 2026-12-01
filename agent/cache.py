"""Simple on-disk JSON cache for search/fetch/LLM outputs and daily model quota state."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any


DEFAULT_CACHE_DIR = Path(".cache")


class DiskCache:
    """Persistent file-backed JSON cache keyed by namespace and payload."""

    def __init__(
        self,
        cache_dir: str | Path = DEFAULT_CACHE_DIR,
        ttl_seconds: int = 86400,
        enabled: bool = True,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.ttl_seconds = ttl_seconds
        self.enabled = enabled

    def _key_path(self, namespace: str, payload: dict[str, Any]) -> Path:
        raw = json.dumps({"ns": namespace, "args": payload}, sort_keys=True, ensure_ascii=False)
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return self.cache_dir / namespace / f"{digest}.json"

    def get(self, namespace: str, payload: dict[str, Any]) -> Any | None:
        """Return cached value if present, enabled, and unexpired; else None."""
        if not self.enabled:
            return None
        path = self._key_path(namespace, payload)
        if not path.exists():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            created_at = float(record.get("created_at", 0))
            if self.ttl_seconds > 0 and (time.time() - created_at) > self.ttl_seconds:
                return None
            return record.get("value")
        except (OSError, ValueError, TypeError):
            return None

    def set(self, namespace: str, payload: dict[str, Any], value: Any) -> None:
        """Persist a JSON-serializable value to disk."""
        if not self.enabled:
            return
        path = self._key_path(namespace, payload)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            record = {"created_at": time.time(), "value": value}
            path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass


def get_quota_file_path(cache_dir: str | Path | None = None) -> Path:
    """Return path to model_quota.json inside the active cache directory."""
    base = Path(cache_dir) if cache_dir is not None else _global_cache.cache_dir
    return base / "model_quota.json"


def load_exhausted_models(quota_file: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """Load non-expired daily-quota-exhausted models from disk, pruning expired ones."""
    path = Path(quota_file) if quota_file is not None else get_quota_file_path()
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
    except (OSError, ValueError, TypeError):
        return {}

    now = time.time()
    active: dict[str, dict[str, Any]] = {}
    changed = False
    for model_name, entry in raw.items():
        if not isinstance(entry, dict):
            changed = True
            continue
        expires_at = float(entry.get("expires_at", 0))
        if expires_at > now:
            active[model_name] = entry
        else:
            changed = True

    if changed:
        try:
            if active:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(active, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                path.unlink(missing_ok=True)
        except OSError:
            pass
    return active

def mark_model_daily_exhausted(
    model_name: str,
    retry_delay_s: float,
    reason: str,
    quota_file: str | Path | None = None,
) -> None:
    """Persist a model's daily-quota cooldown until its retryDelay expires."""
    path = Path(quota_file) if quota_file is not None else get_quota_file_path()
    current = load_exhausted_models(path)
    expires_at = time.time() + max(60.0, float(retry_delay_s))
    current[model_name] = {
        "expires_at": expires_at,
        "retry_delay_s": float(retry_delay_s),
        "reason": reason,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


_global_cache = DiskCache(enabled=True)


def get_cache() -> DiskCache:
    """Return the active disk cache instance."""
    return _global_cache


def configure_cache(enabled: bool = True, cache_dir: str | Path = DEFAULT_CACHE_DIR) -> None:
    """Reconfigure the active disk cache instance."""
    _global_cache.enabled = enabled
    _global_cache.cache_dir = Path(cache_dir)

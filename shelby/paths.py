"""Centralised filesystem paths for all of Shelby's writable state.

Everything Shelby persists (memory, learned skills, webhooks) lives under a single
base directory. Point SHELBY_DATA_DIR at a mounted volume (e.g. /data) and all of it
survives redeploys with no other changes.

Each path also keeps its own specific env override for backwards compatibility.
"""

from __future__ import annotations

import os
from pathlib import Path

# Umbrella base dir. Default "data" (repo-relative) for local dev; set to a
# mounted volume path like "/data" on Railway to persist across redeploys.
DATA_DIR = Path(os.getenv("SHELBY_DATA_DIR", "data"))


def _p(specific_env: str, *parts: str) -> Path:
    override = os.getenv(specific_env)
    return Path(override) if override else DATA_DIR.joinpath(*parts)


def memory_file() -> Path:
    return _p("SHELBY_MEMORY_FILE", "memory.json")


def skills_dir() -> Path:
    return _p("SHELBY_SKILLS_DIR", "skills")


def webhooks_file() -> Path:
    """Registry of incoming webhooks (via the /webhooks API)."""
    return _p("SHELBY_WEBHOOKS_FILE", "webhooks.json")


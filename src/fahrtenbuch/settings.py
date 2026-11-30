"""Runtime configuration, read from environment variables (prefix FB_)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    cookie_secure: bool = True
    timezone: str = "Europe/Berlin"
    session_days: int = 30
    base_url: str = ""  # public URL used in QR codes; empty = derive from request

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            data_dir=Path(os.environ.get("FB_DATA_DIR", "data")),
            cookie_secure=_env_bool("FB_COOKIE_SECURE", True),
            timezone=os.environ.get("FB_TIMEZONE", "Europe/Berlin"),
            session_days=int(os.environ.get("FB_SESSION_DAYS", "30")),
            base_url=os.environ.get("FB_BASE_URL", "").rstrip("/"),
        )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "fahrtenbuch.sqlite3"

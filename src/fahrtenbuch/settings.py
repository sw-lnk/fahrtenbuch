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
    # Host, port and trusted proxy addresses are uvicorn options (see deploy/).
    max_body_bytes: int = 1_000_000
    # Username of an admin created on the first start (empty database); empty = none.
    initial_admin: str = ""

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            data_dir=Path(os.environ.get("FB_DATA_DIR", "data")),
            cookie_secure=_env_bool("FB_COOKIE_SECURE", True),
            timezone=os.environ.get("FB_TIMEZONE", "Europe/Berlin"),
            session_days=int(os.environ.get("FB_SESSION_DAYS", "30")),
            base_url=os.environ.get("FB_BASE_URL", "").rstrip("/"),
            max_body_bytes=int(os.environ.get("FB_MAX_BODY_BYTES", "1000000")),
            initial_admin=os.environ.get("FB_INITIAL_ADMIN", "").strip().lower(),
        )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "fahrtenbuch.sqlite3"

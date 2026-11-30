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
    host: str = "127.0.0.1"
    port: int = 8000
    # Addresses whose X-Forwarded-* headers are trusted (comma-separated IPs/networks, or "*").
    # Only the reverse proxy may be listed, otherwise clients can forge their IP.
    forwarded_allow_ips: str = "127.0.0.1"
    max_body_bytes: int = 1_000_000

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            data_dir=Path(os.environ.get("FB_DATA_DIR", "data")),
            cookie_secure=_env_bool("FB_COOKIE_SECURE", True),
            timezone=os.environ.get("FB_TIMEZONE", "Europe/Berlin"),
            session_days=int(os.environ.get("FB_SESSION_DAYS", "30")),
            base_url=os.environ.get("FB_BASE_URL", "").rstrip("/"),
            host=os.environ.get("FB_HOST", "127.0.0.1"),
            port=int(os.environ.get("FB_PORT", "8000")),
            forwarded_allow_ips=os.environ.get("FB_FORWARDED_ALLOW_IPS", "127.0.0.1"),
            max_body_bytes=int(os.environ.get("FB_MAX_BODY_BYTES", "1000000")),
        )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "fahrtenbuch.sqlite3"

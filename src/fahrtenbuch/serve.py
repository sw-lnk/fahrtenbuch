"""Production server entry point: `fahrtenbuch-serve`.

Reads FB_HOST, FB_PORT and FB_FORWARDED_ALLOW_IPS (see settings.py) and runs uvicorn
with proxy header support, so the app can sit behind any reverse proxy.
"""

from __future__ import annotations

import uvicorn

from .settings import Settings


def main() -> None:
    settings = Settings.from_env()
    uvicorn.run(
        "fahrtenbuch.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
        server_header=False,
    )


if __name__ == "__main__":
    main()

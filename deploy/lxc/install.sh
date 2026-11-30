#!/usr/bin/env bash
# Install or update Fahrtenbuch in a Debian/Ubuntu LXC.
# Run as root from a copy of the repository: bash deploy/lxc/install.sh
set -euo pipefail

APP_DIR=/opt/fahrtenbuch
DATA_DIR=/var/lib/fahrtenbuch
BACKUP_DIR=/var/backups/fahrtenbuch
CONF_DIR=/etc/fahrtenbuch
ENV_FILE="$CONF_DIR/fahrtenbuch.env"
SRC_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$SRC_DIR/deploy/lxc"

if [[ $EUID -ne 0 ]]; then
  echo "Bitte als root ausführen." >&2
  exit 1
fi

# The source copy must live outside APP_DIR, because APP_DIR/src is replaced below.
SRC_REAL="$(realpath "$SRC_DIR")"
APP_REAL="$(realpath -m "$APP_DIR")"
if [[ "$SRC_REAL" == "$APP_REAL" || "$SRC_REAL" == "$APP_REAL"/* ]]; then
  echo "Der Quellordner ($SRC_REAL) liegt in $APP_DIR." >&2
  echo "Bitte das Repository z. B. nach /root/fahrtenbuch-src kopieren und von dort starten:" >&2
  echo "  bash /root/fahrtenbuch-src/deploy/lxc/install.sh" >&2
  exit 1
fi
if [[ ! -f "$SRC_DIR/src/fahrtenbuch/main.py" || ! -f "$SRC_DIR/uv.lock" ]]; then
  echo "Quellordner unvollständig: $SRC_DIR (src/fahrtenbuch oder uv.lock fehlt)." >&2
  exit 1
fi

echo "==> Pakete"
apt-get update -q
apt-get install -y -q --no-install-recommends ca-certificates curl

if ! command -v uv >/dev/null; then
  echo "==> uv installieren (https://astral.sh/uv)"
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
fi

echo "==> Benutzer und Verzeichnisse"
id fahrtenbuch >/dev/null 2>&1 \
  || useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin fahrtenbuch
install -d -o fahrtenbuch -g fahrtenbuch -m 750 "$DATA_DIR"
install -d -o fahrtenbuch -g fahrtenbuch -m 700 "$BACKUP_DIR"
install -d -o root -g fahrtenbuch -m 750 "$CONF_DIR"
install -d -o root -g root -m 755 "$APP_DIR"

echo "==> Programm nach $APP_DIR"
if [[ -f "$DATA_DIR/fahrtenbuch.sqlite3" && -x "$APP_DIR/.venv/bin/fahrtenbuch-admin" ]]; then
  echo "    Sicherung vor dem Update"
  runuser -u fahrtenbuch -- env FB_DATA_DIR="$DATA_DIR" "$APP_DIR/.venv/bin/fahrtenbuch-admin" \
    backup "$BACKUP_DIR/fahrtenbuch-vor-update-$(date +%Y-%m-%d_%H%M%S).sqlite3"
fi
rm -rf "$APP_DIR/src"
cp -r "$SRC_DIR/src" "$SRC_DIR/pyproject.toml" "$SRC_DIR/uv.lock" "$SRC_DIR/README.md" "$APP_DIR/"
# Python (if the system one is too old) and venv live below APP_DIR, readable by the service.
(cd "$APP_DIR" && UV_PYTHON_INSTALL_DIR="$APP_DIR/python" UV_CACHE_DIR=/var/cache/fahrtenbuch-uv \
  uv sync --frozen --no-dev --no-editable)
chmod -R a+rX,go-w "$APP_DIR"

echo "==> Konfiguration und systemd"
NEW_ENV=0
if [[ ! -f "$ENV_FILE" ]]; then
  install -o root -g fahrtenbuch -m 640 "$HERE/fahrtenbuch.env.example" "$ENV_FILE"
  NEW_ENV=1
fi
install -m 644 "$HERE/fahrtenbuch.service" "$HERE/fahrtenbuch-backup.service" \
  "$HERE/fahrtenbuch-backup.timer" /etc/systemd/system/
install -m 755 "$HERE/fahrtenbuch-admin" /usr/local/bin/fahrtenbuch-admin
systemctl daemon-reload
systemctl enable fahrtenbuch.service fahrtenbuch-backup.timer
systemctl start fahrtenbuch-backup.timer

if [[ $NEW_ENV -eq 1 ]]; then
  echo
  echo "Neu angelegt: $ENV_FILE"
  echo "Bitte FB_BASE_URL und FB_FORWARDED_ALLOW_IPS anpassen, dann:"
  echo "  systemctl start fahrtenbuch"
else
  systemctl restart fahrtenbuch.service
  sleep 2
  systemctl --no-pager --lines=5 status fahrtenbuch.service
fi

#!/usr/bin/env bash
# Ботни Ubuntu 24.04 серверига тизим хизмати (systemd) сифатида ўрнатади.
# root сифатида ишга туширинг:   bash deploy/install.sh
# Кодни янгилагандан кейин ҳам қайта ишга тушириш мумкин: .env ва база сақланади.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE="hedef-bot"
APP_USER="hedef"
SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"

if [ "$(id -u)" -ne 0 ]; then
  echo "Бу скриптни root сифатида ишга туширинг: sudo bash deploy/install.sh" >&2
  exit 1
fi

echo "==> 1/5 Python ўрнатилмоқда..."
apt-get update -y
DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  echo "Python 3.11 ёки янгиси керак, серверда: $(python3 --version). Ubuntu 24.04 ўрнатилган сервер олинг." >&2
  exit 1
fi

echo "==> 2/5 Кутубхоналар ўрнатилмоқда..."
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/.venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"

echo "==> 3/5 Созламалар..."
if [ ! -f "$APP_DIR/.env" ]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
fi
mkdir -p "$APP_DIR/data"
if ! id -u "$APP_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
fi
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
chmod 600 "$APP_DIR/.env"

echo "==> 4/5 '$SERVICE' хизмати яратилмоқда..."
cat > "$SYSTEMD_DIR/$SERVICE.service" <<EOF
[Unit]
Description=Hedef Turkiye Telegram bot
After=network-online.target
Wants=network-online.target

[Service]
User=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python -m bot
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$SERVICE" >/dev/null

echo "==> 5/5 Ишга тушириш..."
if grep -Eq '^BOT_TOKEN=[0-9]+:.+' "$APP_DIR/.env" && grep -Eq '^ADMIN_IDS=[0-9]' "$APP_DIR/.env"; then
  systemctl restart "$SERVICE"
  echo
  echo "ТАЙЁР: бот ишга тушди."
  echo "Логни кўриш учун:  journalctl -u $SERVICE -f"
else
  echo
  echo "Энди .env файлини тўлдиринг:   nano $APP_DIR/.env"
  echo "Кейин ботни ишга туширинг:     systemctl restart $SERVICE"
fi

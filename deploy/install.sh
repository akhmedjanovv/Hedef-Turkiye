#!/usr/bin/env bash
# Ботни Ubuntu 24.04 серверига тизим хизмати (systemd) сифатида ўрнатади.
# root сифатида ишга туширинг:   bash deploy/install.sh
# Бот токени ва админ ID'сини скрипт ўзи сўрайди, охирида бот ишлаётганини текширади.
# Кодни янгилагандан кейин ҳам қайта ишга тушириш мумкин: .env ва база сақланади.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$APP_DIR/.env"
SERVICE="hedef-bot"
APP_USER="hedef"
SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"
TOKEN_RE='^[0-9]{5,}:[A-Za-z0-9_-]{30,}$'
IDS_RE='^[0-9]{3,}(,[0-9]{3,})*$'

# Asks for a .env value when it is still empty and someone is at the keyboard.
ask_value() {
  local key="$1" question="$2" pattern="$3" value
  if grep -Eq "^${key}=.+" "$ENV_FILE" || [ ! -t 0 ]; then
    return 0
  fi
  for _ in 1 2 3; do
    read -r -p "$question " value || value=""
    value="${value//[[:space:]]/}"
    if [[ "$value" =~ $pattern ]]; then
      if grep -q "^${key}=" "$ENV_FILE"; then
        sed -i "s|^${key}=.*|${key}=${value}|" "$ENV_FILE"
      else
        echo "${key}=${value}" >> "$ENV_FILE"
      fi
      return 0
    fi
    echo "Нотўғри кўринишда, қайтадан киритинг."
  done
}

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
if [ ! -f "$ENV_FILE" ]; then
  cp "$APP_DIR/.env.example" "$ENV_FILE"
fi
ask_value BOT_TOKEN "Бот токенини қўйинг (@BotFather берган, масалан 123456789:AAH...):" "$TOKEN_RE"
ask_value ADMIN_IDS "Telegram ID'ингизни ёзинг (@userinfobot кўрсатган рақам):" "$IDS_RE"
mkdir -p "$APP_DIR/data"
if ! id -u "$APP_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
fi
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
chmod 600 "$ENV_FILE"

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
if ! grep -Eq '^BOT_TOKEN=[0-9]+:.+' "$ENV_FILE" || ! grep -Eq '^ADMIN_IDS=[0-9]' "$ENV_FILE"; then
  echo
  echo "Энди .env файлини тўлдиринг:   nano $ENV_FILE"
  echo "Кейин ботни ишга туширинг:     systemctl restart $SERVICE"
  exit 0
fi

started_at="$(date '+%Y-%m-%d %H:%M:%S')"
systemctl restart "$SERVICE"
for _ in $(seq 1 30); do
  username="$(journalctl -u "$SERVICE" --since "$started_at" --no-pager -o cat 2>/dev/null \
    | grep -m1 'is running' | grep -o '@[A-Za-z0-9_]*' || true)"
  if [ -n "$username" ]; then
    echo
    echo "ТАЙЁР: бот $username ишлаяпти. Telegram'да унга /start юборинг."
    exit 0
  fi
  sleep 1
done
echo
echo "Бот ишга тушмади. Охирги ёзувлар:"
journalctl -u "$SERVICE" --since "$started_at" --no-pager -o cat 2>/dev/null | tail -n 15 || true
echo
echo "Токен ёки ID'ни тузатиш учун:  nano $ENV_FILE"
echo "Кейин қайта ишга туширинг:      systemctl restart $SERVICE"
exit 1

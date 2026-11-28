#!/usr/bin/env bash
# One-command installer for an Ubuntu VPS that may already host a website.
#   curl -fsSL https://raw.githubusercontent.com/<user>/whatsapp-ai-agent/main/deploy/install.sh | sudo bash -s bot.example.com https://github.com/<user>/whatsapp-ai-agent.git
# - Detects nginx / Apache / Caddy / nothing on ports 80+443 and adds ONLY a new site for the bot's subdomain.
# - Never edits your existing website config.
# - Asks for your keys and writes them to /opt/whatsapp-ai-agent/.env (readable by root and the bot only).
# Safe to run again: it updates the code and keeps your .env.
set -euo pipefail

DOMAIN="${1:?usage: install.sh bot.yourdomain.com <git-repo-url>}"
REPO="${2:?usage: install.sh bot.yourdomain.com <git-repo-url>}"
APP=/opt/whatsapp-ai-agent
PORT=8000
say() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31mERROR: %s\033[0m\n' "$*"; exit 1; }
# Keys can be passed as environment variables (WA_TOKEN, WA_PHONE_ID, WA_APP_SECRET, OPENROUTER_KEY, OWNER_NUMBER)
# for non-interactive runs; anything missing is asked for in the terminal.
ask() { local var="$1" v="${!1:-}"; [ -n "$v" ] || read -r -p "$2: " v </dev/tty; printf '%s' "$v"; }

[ "$(id -u)" = 0 ] || die "run as root (prefix with sudo)"

say "Checking DNS for $DOMAIN"
MYIP=$(curl -fsS4 https://api.ipify.org || true)
DNSIP=$(getent ahostsv4 "$DOMAIN" | awk 'NR==1{print $1}' || true)
echo "server IP: ${MYIP:-unknown}   $DOMAIN -> ${DNSIP:-not found}"
[ -n "$DNSIP" ] || die "$DOMAIN does not resolve yet. Add an A record '${DOMAIN%%.*}' -> ${MYIP:-your server IP}, wait 5-10 min, run again."
[ -z "$MYIP" ] || [ "$DNSIP" = "$MYIP" ] || die "$DOMAIN points to $DNSIP but this server is $MYIP. Fix the A record and run again."

ss -ltn | grep -q ":$PORT " && ! systemctl is-active --quiet whatsapp-agent && die "port $PORT is already used by another program on this server"

say "Installing system packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git python3 python3-venv curl >/dev/null

say "Downloading the bot to $APP"
if [ -d "$APP/.git" ]; then git -C "$APP" pull -q; else git clone -q "$REPO" "$APP"; fi
id -u waagent >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin waagent
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
mkdir -p "$APP/data"

if [ ! -f "$APP/.env" ]; then
  say "Enter your keys (paste each one, then press Enter)"
  WT=$(ask WA_TOKEN "Meta WhatsApp access token (EAA...)")
  PID=$(ask WA_PHONE_ID "Phone Number ID")
  SEC=$(ask WA_APP_SECRET "Meta App secret (App settings > Basic)")
  ORK=$(ask OPENROUTER_KEY "OpenRouter API key (sk-or-...)")
  OWN=$(ask OWNER_NUMBER "Your WhatsApp number for alerts, digits with country code (e.g. 919319013331)")
  VT=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
  # Written directly (not from .env.example) so the install works even if hidden files were not uploaded.
  cat > "$APP/.env" <<ENV
WHATSAPP_TOKEN=$WT
WHATSAPP_PHONE_NUMBER_ID=$PID
WHATSAPP_APP_SECRET=$SEC
WHATSAPP_VERIFY_TOKEN=$VT
GRAPH_API_VERSION=v25.0
OPENROUTER_API_KEY=$ORK
OPENROUTER_MODEL=anthropic/claude-sonnet-4.5
CALCOM_API_KEY=
CALCOM_EVENT_TYPE_ID=
TIMEZONE=Asia/Kolkata
OWNER_WHATSAPP_NUMBER=$OWN
DB_PATH=data/agent.db
ENV
else
  say "Keeping existing $APP/.env"
fi
chown -R waagent:waagent "$APP"
chmod 600 "$APP/.env"

say "Starting the bot service"
cat > /etc/systemd/system/whatsapp-agent.service <<UNIT
[Unit]
Description=WhatsApp AI Agent
After=network.target

[Service]
User=waagent
WorkingDirectory=$APP
ExecStart=$APP/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port $PORT
Restart=always

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable -q whatsapp-agent
systemctl restart whatsapp-agent
sleep 3
curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null || { journalctl -u whatsapp-agent -n 30 --no-pager; die "bot did not start"; }

say "Connecting $DOMAIN (HTTPS)"
WEB=none
systemctl is-active --quiet nginx && WEB=nginx
systemctl is-active --quiet apache2 && WEB=apache
systemctl is-active --quiet caddy && WEB=caddy
if [ "$WEB" = none ] && ss -ltn | grep -qE ':(80|443) '; then
  ss -ltnp | grep -E ':(80|443) ' || true
  die "Something other than nginx/Apache/Caddy is using ports 80/443 (maybe Docker or a control panel). The bot is running on 127.0.0.1:$PORT; send this output to your assistant."
fi
echo "web server detected: $WEB"

case "$WEB" in
  nginx)
    cat > /etc/nginx/sites-available/whatsapp-agent <<NGX
server {
    listen 80;
    server_name $DOMAIN;
    location / {
        proxy_pass http://127.0.0.1:$PORT;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
NGX
    ln -sf /etc/nginx/sites-available/whatsapp-agent /etc/nginx/sites-enabled/whatsapp-agent
    nginx -t && systemctl reload nginx
    apt-get install -y -qq certbot python3-certbot-nginx >/dev/null
    certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email --redirect
    ;;
  apache)
    a2enmod -q proxy proxy_http headers >/dev/null
    cat > /etc/apache2/sites-available/whatsapp-agent.conf <<APC
<VirtualHost *:80>
    ServerName $DOMAIN
    ProxyPreserveHost On
    ProxyPass / http://127.0.0.1:$PORT/
    ProxyPassReverse / http://127.0.0.1:$PORT/
</VirtualHost>
APC
    a2ensite -q whatsapp-agent && apache2ctl configtest && systemctl reload apache2
    apt-get install -y -qq certbot python3-certbot-apache >/dev/null
    certbot --apache -d "$DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email --redirect
    ;;
  caddy)
    grep -q "^$DOMAIN" /etc/caddy/Caddyfile || printf '\n%s {\n    reverse_proxy 127.0.0.1:%s\n}\n' "$DOMAIN" "$PORT" >> /etc/caddy/Caddyfile
    systemctl reload caddy
    ;;
  none)
    apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https gnupg >/dev/null
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
    apt-get update -qq && apt-get install -y -qq caddy >/dev/null
    printf '%s {\n    reverse_proxy 127.0.0.1:%s\n}\n' "$DOMAIN" "$PORT" > /etc/caddy/Caddyfile
    systemctl restart caddy
    ;;
esac

sleep 5
say "Checking https://$DOMAIN/health"
curl -fsS "https://$DOMAIN/health" && echo || echo "(HTTPS not answering yet - certificates can take a minute; try: curl https://$DOMAIN/health)"

VT=$(grep ^WHATSAPP_VERIFY_TOKEN "$APP/.env" | cut -d= -f2)
cat <<DONE

==================== DONE ====================
Paste these into Meta: WhatsApp > Configuration > Webhook > Edit
  Callback URL : https://$DOMAIN/webhook
  Verify token : $VT
Then click Verify and save, and subscribe to the "messages" field.

Useful commands:
  journalctl -u whatsapp-agent -f        # live logs
  nano $APP/knowledge/business.md        # edit what the bot knows
  nano $APP/.env && systemctl restart whatsapp-agent   # change keys
==============================================
DONE

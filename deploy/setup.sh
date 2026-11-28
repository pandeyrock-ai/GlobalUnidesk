#!/usr/bin/env bash
# Run on a fresh Ubuntu 22.04/24.04 VPS as root:  sudo bash deploy/setup.sh your.domain.com
# Prereq: the domain's DNS A record points to this server's IP, and the project is at /opt/whatsapp-ai-agent with .env filled.
set -euo pipefail
DOMAIN="${1:?usage: setup.sh your.domain.com}"
APP=/opt/whatsapp-ai-agent

apt-get update
apt-get install -y python3 python3-venv debian-keyring debian-archive-keyring apt-transport-https curl gnupg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
apt-get update && apt-get install -y caddy

id -u waagent >/dev/null 2>&1 || useradd --system --home "$APP" waagent
cd "$APP"
python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
mkdir -p data && chown -R waagent:waagent "$APP"
chmod 600 .env

cat > /etc/systemd/system/whatsapp-agent.service <<UNIT
[Unit]
Description=WhatsApp AI Agent
After=network.target

[Service]
User=waagent
WorkingDirectory=$APP
ExecStart=$APP/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=always

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/caddy/Caddyfile <<CADDY
$DOMAIN {
    reverse_proxy 127.0.0.1:8000
}
CADDY

systemctl daemon-reload
systemctl enable --now whatsapp-agent
systemctl restart caddy
echo "Done. Webhook URL: https://$DOMAIN/webhook   Health: https://$DOMAIN/health"

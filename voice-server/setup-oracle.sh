#!/usr/bin/env bash
# One-command install on an Oracle Cloud "Always Free" Ubuntu VM (Ampere A1, 4 OCPU / 24 GB).
# Usage:  HF_TOKEN=hf_xxx bash setup-oracle.sh
# Before running: accept the terms at https://huggingface.co/kyutai/pocket-tts, and in the Oracle console
# open ports 80 and 443 (Networking > VCN > Security List > Ingress rules).
set -euo pipefail
: "${HF_TOKEN:?Set HF_TOKEN to your Hugging Face read token}"
DIR=$HOME/palora-voice
IP=$(curl -s https://api.ipify.org)
HOST="${IP//./-}.sslip.io"   # free hostname so Caddy can get an HTTPS certificate
sudo apt-get update -y && sudo apt-get install -y python3-venv python3-pip ffmpeg debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt-get update -y && sudo apt-get install -y caddy
mkdir -p "$DIR" && cp server.py requirements.txt "$DIR"/ && cd "$DIR"
python3 -m venv .venv && .venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q torch --index-url https://download.pytorch.org/whl/cpu && .venv/bin/pip install -q -r requirements.txt
SECRET=$(python3 -c "import secrets;print(secrets.token_urlsafe(32))")
printf "VOICE_SERVER_SECRET=%s\nHF_TOKEN=%s\n" "$SECRET" "$HF_TOKEN" > .env && chmod 600 .env
sudo tee /etc/systemd/system/palora-voice.service >/dev/null <<UNIT
[Unit]
Description=Palora voice server
After=network.target
[Service]
User=$USER
WorkingDirectory=$DIR
EnvironmentFile=$DIR/.env
ExecStart=$DIR/.venv/bin/uvicorn server:app --host 127.0.0.1 --port 8100
Restart=always
[Install]
WantedBy=multi-user.target
UNIT
echo "$HOST { reverse_proxy 127.0.0.1:8100 }" | sudo tee /etc/caddy/Caddyfile >/dev/null
sudo iptables -I INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT && sudo netfilter-persistent save 2>/dev/null || true
sudo systemctl daemon-reload && sudo systemctl enable --now palora-voice && sudo systemctl restart caddy
echo; echo "Done. Add these to the Palora backend environment (Render):"
echo "VOICE_SERVER_URL=https://$HOST"; echo "VOICE_SERVER_SECRET=$SECRET"
echo "Check: curl https://$HOST/health   (first start downloads the model, ~1-2 min)"

#!/usr/bin/env bash
# One-shot setup for ROIzor Studio on an Ubuntu 22.04/24.04 Azure VM.
# Run from the repo root on the VM:  bash deploy/azure/setup_vm.sh
# Re-run it after a git pull to rebuild and restart.
#
# Required (see README):
#   STUDIO_DOMAIN    DNS name of the VM, e.g. studio-x.eastus.cloudapp.azure.com
#   ENTRA_TENANT_ID  Directory (tenant) ID of the app registration
#   ENTRA_CLIENT_ID  Application (client) ID of the app registration
#   KEY_VAULT_NAME   Key Vault with OAUTH2-PROXY-CLIENT-SECRET (and model settings)
# Optional: CERT_EMAIL (Let's Encrypt expiry notices), SEED (default 42).
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
SEED="${SEED:-42}"
: "${STUDIO_DOMAIN:?set STUDIO_DOMAIN}" "${ENTRA_TENANT_ID:?set ENTRA_TENANT_ID}"
: "${ENTRA_CLIENT_ID:?set ENTRA_CLIENT_ID}" "${KEY_VAULT_NAME:?set KEY_VAULT_NAME}"
OAUTH2_PROXY_VERSION=7.8.1
cd "$APP_DIR"

echo "==> System packages"
sudo apt-get update -y
sudo apt-get install -y nginx certbot jq curl ca-certificates git make

if ! command -v node >/dev/null || [ "$(node -v | cut -c2- | cut -d. -f1)" -lt 20 ]; then
  echo "==> Node.js 20"
  curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi

if ! command -v uv >/dev/null && [ ! -x "$HOME/.local/bin/uv" ]; then
  echo "==> uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"
UV="$(command -v uv)"

echo "==> Python environment"
"$UV" sync --all-extras

if [ ! -f .env ]; then
  cp .env.example .env
  echo "    Created .env from .env.example (offline mode). Edit it to set MODEL_PROVIDER and keys."
fi
chmod 600 .env

if [ ! -f data/out/meta.json ]; then
  echo "==> Generating dataset (seed $SEED)"
  "$UV" run python data/generate.py --seed "$SEED" --out data/out
fi

echo "==> Frontend build"
(cd frontend/roizor-studio && npm ci && npm run build)
sudo mkdir -p /var/www/studio
sudo rm -rf /var/www/studio/*
sudo cp -r frontend/roizor-studio/dist/. /var/www/studio/

echo "==> API service"
chmod +x deploy/azure/fetch_secrets.sh
sed -e "s|__USER__|$(whoami)|" -e "s|__APP_DIR__|$APP_DIR|" -e "s|__UV__|$UV|" \
  -e "s|__KEY_VAULT__|$KEY_VAULT_NAME|" \
  deploy/azure/studio-api.service | sudo tee /etc/systemd/system/studio-api.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable studio-api
sudo systemctl restart studio-api

echo "==> oauth2-proxy (Entra ID sign-in)"
if ! /usr/local/bin/oauth2-proxy --version 2>/dev/null | grep -q "v$OAUTH2_PROXY_VERSION"; then
  ARCH="$(dpkg --print-architecture)"
  NAME="oauth2-proxy-v$OAUTH2_PROXY_VERSION.linux-$ARCH"
  TMP="$(mktemp -d)"
  curl -fsSL -o "$TMP/o.tgz" "https://github.com/oauth2-proxy/oauth2-proxy/releases/download/v$OAUTH2_PROXY_VERSION/$NAME.tar.gz"
  tar -xzf "$TMP/o.tgz" -C "$TMP"
  sudo install -m 755 "$TMP/$NAME/oauth2-proxy" /usr/local/bin/oauth2-proxy
  rm -rf "$TMP"
fi
sudo mkdir -p /etc/oauth2-proxy
sed -e "s|__TENANT_ID__|$ENTRA_TENANT_ID|" -e "s|__CLIENT_ID__|$ENTRA_CLIENT_ID|" \
  -e "s|__DOMAIN__|$STUDIO_DOMAIN|" deploy/azure/oauth2-proxy.cfg \
  | sudo tee /etc/oauth2-proxy/oauth2-proxy.cfg >/dev/null
sudo chmod 644 /etc/oauth2-proxy/oauth2-proxy.cfg
if [ ! -f /etc/oauth2-proxy/cookie.env ]; then
  # Signs session cookies; only ever on this VM. Delete it to sign everyone out.
  echo "OAUTH2_PROXY_COOKIE_SECRET=$(openssl rand -hex 16)" | sudo tee /etc/oauth2-proxy/cookie.env >/dev/null
  sudo chmod 600 /etc/oauth2-proxy/cookie.env
fi
sed -e "s|__APP_DIR__|$APP_DIR|" -e "s|__KEY_VAULT__|$KEY_VAULT_NAME|" \
  deploy/azure/oauth2-proxy.service | sudo tee /etc/systemd/system/oauth2-proxy.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable oauth2-proxy
sudo systemctl restart oauth2-proxy

echo "==> HTTPS certificate for $STUDIO_DOMAIN"
if [ ! -f "/etc/letsencrypt/live/$STUDIO_DOMAIN/fullchain.pem" ]; then
  if [ -n "${CERT_EMAIL:-}" ]; then EMAIL_ARG=(-m "$CERT_EMAIL"); else EMAIL_ARG=(--register-unsafely-without-email); fi
  sudo systemctl stop nginx
  sudo certbot certonly --standalone --non-interactive --agree-tos "${EMAIL_ARG[@]}" -d "$STUDIO_DOMAIN" \
    --pre-hook "systemctl stop nginx" --post-hook "systemctl start nginx"
fi

echo "==> nginx"
sudo rm -f /etc/nginx/studio.htpasswd
sed "s|__DOMAIN__|$STUDIO_DOMAIN|g" deploy/azure/nginx-studio.conf \
  | sudo tee /etc/nginx/sites-available/studio >/dev/null
sudo ln -sf /etc/nginx/sites-available/studio /etc/nginx/sites-enabled/studio
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl restart nginx

echo "==> Health check"
sleep 2
curl -fsS -H "Host: 127.0.0.1:8000" http://127.0.0.1:8000/api/syndicate/workflow >/dev/null \
  && echo "    API OK" || { echo "    API not answering: sudo journalctl -u studio-api -n 50"; exit 1; }

systemctl is-active --quiet oauth2-proxy \
  && echo "    Sign-in OK" || { echo "    oauth2-proxy not running: sudo journalctl -u oauth2-proxy -n 50"; exit 1; }
echo "Done. Open https://$STUDIO_DOMAIN/ and sign in with your Microsoft work account."

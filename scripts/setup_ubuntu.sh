#!/usr/bin/env bash
# Ubuntu environment setup script for VirtualBox local development and Amazon EC2 deployment.
# Pass --prod to also install Redis, Nginx, and Certbot for EC2 production hosting.

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

PROD_MODE=false
if [ "${1:-}" = "--prod" ]; then
  PROD_MODE=true
fi

echo "[1/5] Updating apt and installing Python 3, pip, and venv..."
sudo apt-get update -y
sudo apt-get install -y python3 python3-pip python3-venv curl

if [ "$PROD_MODE" = true ]; then
  echo "[2/5] Installing Redis, Nginx, and Certbot for production..."
  sudo apt-get install -y redis-server nginx certbot python3-certbot-nginx
  sudo systemctl enable --now redis-server
  sudo systemctl enable --now nginx
else
  echo "[2/5] Skipping Redis/Nginx (pass --prod on EC2 to install them)."
fi

echo "[3/5] Creating Python virtual environment (.venv)..."
python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate

echo "[4/5] Installing Python dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

echo "[5/5] Setting up .env file..."
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Edit .env and set OPENWEATHER_API_KEY (or AWS_SSM_PARAM_NAME)."
else
  echo ".env already exists; keeping existing configuration."
fi

echo ""
echo "Setup complete!"
echo "Next steps:"
echo "  1. Edit .env (set OPENWEATHER_API_KEY or AWS_SSM_PARAM_NAME, or DEMO_MODE=true)."
echo "  2. Activate venv: source .venv/bin/activate"
echo "  3. Test API key:  python3 scripts/test_api_connection.py --city London"
echo "  4. Local dev:     python3 app.py"
echo "  5. Production:    gunicorn -w 4 -b 127.0.0.1:5000 --timeout 30 --access-logfile - app:app"

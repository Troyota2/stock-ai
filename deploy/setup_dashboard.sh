#!/usr/bin/env bash
# One-time (and safe to re-run) dashboard setup on the EC2.
# Run from the server:  bash ~/stock-ai/deploy/setup_dashboard.sh
set -euo pipefail
cd ~/stock-ai
PORT=3060
NAME=stock-ai-dashboard

echo "==> 1/4 Python virtual environment"
if [ ! -x venv/bin/pip ]; then
  rm -rf venv
  if ! python3 -m venv venv 2>/dev/null; then
    echo "    installing python3-venv (Ubuntu needs it for venvs)"
    rm -rf venv
    sudo apt-get update -qq && sudo apt-get install -y -qq python3-venv
    python3 -m venv venv
  fi
fi
venv/bin/pip install --quiet --upgrade pip
venv/bin/pip install --quiet -r requirements.txt
python3 db.py

echo "==> 2/4 PM2 process ($NAME on port $PORT)"
if pm2 describe "$NAME" >/dev/null 2>&1; then
  pm2 restart "$NAME" --update-env
else
  if ss -ltn | grep -q ":$PORT "; then
    echo "    ERROR: port $PORT is already used by something else. Stopping." >&2
    exit 1
  fi
  pm2 start venv/bin/uvicorn --name "$NAME" --interpreter none -- \
    dashboard.app:app --host 127.0.0.1 --port "$PORT"
fi
pm2 save

echo "==> 3/4 Nginx site"
sudo cp deploy/nginx-stocks.conf /etc/nginx/sites-available/stocks.tannerplayz.com
sudo ln -sf /etc/nginx/sites-available/stocks.tannerplayz.com /etc/nginx/sites-enabled/stocks.tannerplayz.com
sudo nginx -t
sudo systemctl reload nginx

echo "==> 4/4 Checks"
sleep 3
curl -fsS "http://127.0.0.1:$PORT/api/status" && echo "  <- app answers directly"
curl -fsS -H "Host: stocks.tannerplayz.com" http://127.0.0.1/api/status && echo "  <- Nginx routes stocks.tannerplayz.com to it"
free -m | awk '/Mem:/ {printf "    RAM: %d MB used of %d MB\n", $3, $2}'
echo "Done. Open https://stocks.tannerplayz.com"

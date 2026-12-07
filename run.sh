#!/usr/bin/env bash
# Laya Page Watch — ek command me setup + run.
# Pehli baar: venv banega, packages lagenge, Chromium download hoga
# aur Laya model (~1.3 GB) HF se aayega — time lagega, loader dikhega.
set -e
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

pip install -q -r requirements.txt
python -m playwright install chromium

echo ""
echo "=================================================="
echo "  Dashboard:  http://localhost:8400"
echo "  Chromium window khud khulegi — jo page khologe"
echo "  uska verdict dashboard par live dikhega."
echo "  Band karne ke liye: Ctrl+C"
echo "=================================================="
echo ""
exec uvicorn app.main:app --host 127.0.0.1 --port 8400

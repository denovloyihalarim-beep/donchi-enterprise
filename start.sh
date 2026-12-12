#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && . .venv/bin/activate
  pip install -r requirements.txt && python -m playwright install chromium
else
  . .venv/bin/activate
fi
if [ ! -f .env ]; then cp .env.example .env; echo ".env faylini to'ldiring va qayta ishga tushiring"; exit 1; fi
python bot.py

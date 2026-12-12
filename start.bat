@echo off
cd /d %~dp0
if not exist .venv (
  python -m venv .venv
  call .venv\Scripts\activate
  pip install -r requirements.txt
  python -m playwright install chromium
) else (
  call .venv\Scripts\activate
)
if not exist .env (
  copy .env.example .env
  echo .env faylini to'ldiring, keyin start.bat ni qayta ishga tushiring
  notepad .env
  exit /b
)
python bot.py
pause

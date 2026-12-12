"""Qarzdorlarga SMS eslatma — Eskiz.uz orqali (so'mda to'lanadi)."""
import asyncio
import datetime as dt
import json
import logging
import os
from pathlib import Path

import aiohttp

log = logging.getLogger("mezon-sms")

EMAIL = os.getenv("ESKIZ_EMAIL", "")
PASSWORD = os.getenv("ESKIZ_PASSWORD", "")
SENDER = os.getenv("ESKIZ_FROM", "4546")
API = "https://notify.eskiz.uz/api"
CONTACT = os.getenv("SMS_CONTACT", "+998919102622")
# {ism} {summa} {dokon} {telefon} — Eskiz kabinetida shu matn shabloni tasdiqlangan bo'lishi kerak
TEMPLATE = os.getenv("SMS_TEMPLATE",
                     "Hurmatli {ism}! {dokon} oldidagi qarzingiz {summa} so'm. Iltimos, to'lovni amalga oshiring. "
                     "Ma'lumot uchun: {telefon}")
SENT_LOG = Path(os.getenv("OUTPUT_DIR", Path(__file__).resolve().parent / "natijalar")) / "sms_log.json"

_token = None


def ready_problem() -> str:
    if EMAIL and PASSWORD:
        return ""
    return ("SMS sozlanmagan: Railway → MEZON-AGENT-BOT → Variables'ga ESKIZ_EMAIL va ESKIZ_PASSWORD qo'shing "
            "(eskiz.uz kabinetidagi login va parol).")


def render(d: dict) -> str:
    summa = f"{int(round(d['qarz'])):,}".replace(",", " ")
    return TEMPLATE.format(ism=d["ism"], summa=summa, dokon=d.get("dokon") or "Mezon", telefon=CONTACT)


async def _login(s: aiohttp.ClientSession) -> str:
    global _token
    async with s.post(f"{API}/auth/login", data={"email": EMAIL, "password": PASSWORD}) as r:
        data = await r.json(content_type=None)
        if r.status != 200 or "data" not in data:
            raise RuntimeError(f"Eskiz login xato ({r.status}): {data}")
        _token = data["data"]["token"]
        return _token


async def send(phone: str, text: str) -> dict:
    """phone: +998XXXXXXXXX yoki 998XXXXXXXXX."""
    if ready_problem():
        raise RuntimeError(ready_problem())
    num = "".join(c for c in phone if c.isdigit())
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
        tok = _token or await _login(s)
        for attempt in range(2):
            async with s.post(f"{API}/message/sms/send", headers={"Authorization": f"Bearer {tok}"},
                              data={"mobile_phone": num, "message": text, "from": SENDER}) as r:
                data = await r.json(content_type=None)
                if r.status == 401 and attempt == 0:
                    tok = await _login(s)
                    continue
                if r.status >= 300:
                    raise RuntimeError(f"Eskiz {r.status}: {str(data)[:300]}")
                return data
    raise RuntimeError("Eskiz: token yangilanmadi")


def _sent_today() -> set:
    try:
        d = json.loads(SENT_LOG.read_text())
    except Exception:
        return set()
    today = dt.date.today().isoformat()
    return {k for k, v in d.items() if v == today}


def _mark(ids):
    try:
        d = json.loads(SENT_LOG.read_text())
    except Exception:
        d = {}
    today = dt.date.today().isoformat()
    d.update({i: today for i in ids})
    SENT_LOG.parent.mkdir(parents=True, exist_ok=True)
    SENT_LOG.write_text(json.dumps(d))


async def send_many(items: list[dict]) -> str:
    """Send reminders; skips anyone already reminded today. Returns a short report."""
    if ready_problem():
        return ready_problem()
    done_today = _sent_today()
    ok, skipped, errors, sent_ids = 0, 0, [], []
    for d in items:
        if d["id"] in done_today:
            skipped += 1
            continue
        try:
            await send(d["tel_normal"], render(d))
            ok += 1
            sent_ids.append(d["id"])
        except Exception as e:
            errors.append(f"{d['ism']}: {e}")
            if "login" in str(e).lower() or "401" in str(e):
                break
        await asyncio.sleep(0.3)
    _mark(sent_ids)
    rep = f"✉️ {ok} ta SMS yuborildi."
    if skipped:
        rep += f" {skipped} tasiga bugun allaqachon yuborilgan edi."
    if errors:
        rep += "\nXatolar:\n" + "\n".join(errors[:15])
    return rep

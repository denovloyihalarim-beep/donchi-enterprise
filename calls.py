"""Qarzdorlar: Mezon bazasidan o'qish va ElevenLabs agenti orqali real telefon qo'ng'iroqlari."""
import asyncio
import html
import json
import logging
import os
import re
from pathlib import Path

import aiohttp

log = logging.getLogger("mezon-calls")

DATABASE_URL = os.getenv("DATABASE_URL", "")
STORE_ID = os.getenv("MEZON_STORE_ID", "")
KEY = os.getenv("ELEVENLABS_API_KEY", "")
VOICE = os.getenv("ELEVENLABS_VOICE_ID", "")
PHONE_ID = os.getenv("ELEVENLABS_PHONE_NUMBER_ID", "")
PROVIDER = os.getenv("CALL_PROVIDER", "twilio").lower()  # twilio | sip
API = "https://api.elevenlabs.io"
STATE = Path(os.getenv("OUTPUT_DIR", Path(__file__).resolve().parent / "natijalar")) / "agent_state.json"
MAX_PARALLEL = int(os.getenv("CALL_PARALLEL", "2"))

report_hook = None  # async (text, audio_path|None)

AGENT_PROMPT = """Sen {{store_name}} do'konining xushmuomala yordamchisisan (sun'iy intellekt). Mijoz bilan faqat o'zbek tilida,
hurmat bilan, qisqa gaplash. Maqsad: mijozga qarzini eslatish va qachon to'lashini aniq kelishib olish.

Ma'lumot: mijoz — {{customer_name}}, qarz — {{debt_amount}} so'm, oxirgi xarid — {{last_purchase}}.

Qoidalar:
- O'zingni AI yordamchi deb tanishtir. Hech qachon tahdid qilma, qo'pol gapirma, uyaltirma.
- Qarz summasini bir marta aniq ayt. Mijoz e'tiroz bildirsa yoki summa noto'g'ri desa — tortishma, "do'kon egasiga
  yetkazaman" de.
- To'lov sanasini so'ra va aniq kunni takrorlab tasdiqla ("Demak, juma, 20-dekabr kuni, to'g'rimi?").
- Mijoz band bo'lsa yoki boshqa odam ko'tarsa — kechirim so'ra va xayrlash.
- Suhbat 2 daqiqadan oshmasin. Oxirida rahmat ayt va xayrlash."""

FIRST_MSG = ("Assalomu alaykum, {{customer_name}}! Men {{store_name}} do'konining sun'iy intellekt yordamchisiman. "
             "Bir daqiqa vaqtingizni olsam bo'ladimi?")


def _state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def _save(d):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(d))


def norm_phone(p: str) -> str:
    d = re.sub(r"\D", "", p or "")
    if len(d) == 9:
        d = "998" + d
    if d.startswith("8") and len(d) == 10:
        d = "998" + d[1:]
    return "+" + d if len(d) == 12 and d.startswith("998") else ""


def ready_problem() -> str:
    """Why real calls cannot start yet ('' if everything is configured)."""
    miss = [k for k, v in (("ELEVENLABS_API_KEY", KEY), ("ELEVENLABS_VOICE_ID", VOICE), ("ELEVENLABS_PHONE_NUMBER_ID", PHONE_ID)) if not v]
    if not miss:
        return ""
    return ("Qo'ng'iroq uchun sozlanmagan: " + ", ".join(miss) + ".\nRailway → MEZON-AGENT-BOT → Variables'ga qo'shing. "
            "Telefon raqam: Twilio raqamini ElevenLabs → Phone Numbers'ga import qilib, ID sini yozing.")


def fmt(n) -> str:
    return f"{int(round(n)):,}".replace(",", " ")


# ---------------- database ----------------
_pool = None


async def pool():
    global _pool
    if _pool is None:
        if not DATABASE_URL:
            raise RuntimeError("DATABASE_URL yo'q — Railway'da ${{Postgres.DATABASE_URL}} ni ulang")
        import asyncpg
        _pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=3)
    return _pool


async def stores():
    async with (await pool()).acquire() as c:
        rows = await c.fetch("SELECT s.id, s.name, (SELECT COUNT(*) FROM customers c WHERE c.store_id=s.id) AS mijozlar "
                             "FROM stores s ORDER BY mijozlar DESC")
    return [dict(r) for r in rows]


DEBT_SQL = """
SELECT c.id, c.name, c.phone, s.name AS store_name,
  COALESCE((SELECT SUM(x.debt) FROM sales x WHERE x.customer_id=c.id
            AND NOT EXISTS (SELECT 1 FROM mezon_sale_voids v WHERE v.sale_id=x.id)),0)
 -COALESCE((SELECT SUM(d.amount) FROM debt_payments d WHERE d.customer_id=c.id),0)
 -COALESCE((SELECT SUM(r.credit_reduction) FROM sale_returns r WHERE r.customer_id=c.id
            AND NOT EXISTS (SELECT 1 FROM mezon_sale_voids v WHERE v.sale_id=r.sale_id)),0) AS balance,
  (SELECT MAX(x.created_at) FROM sales x WHERE x.customer_id=c.id AND x.debt>0) AS last_debt_sale,
  (SELECT MAX(d.created_at) FROM debt_payments d WHERE d.customer_id=c.id) AS last_payment
FROM customers c JOIN stores s ON s.id=c.store_id
WHERE ($1='' OR c.store_id=$1)
"""


async def debtors(min_amount: float = 1, limit: int = 1000, search: str = "", store_id: str = ""):
    sid = store_id or STORE_ID
    async with (await pool()).acquire() as c:
        async with c.transaction(readonly=True):
            try:
                rows = await c.fetch(DEBT_SQL, sid)
            except Exception as e:
                if "mezon_sale_voids" not in str(e):
                    raise
                rows = await c.fetch(DEBT_SQL.replace(
                    "AND NOT EXISTS (SELECT 1 FROM mezon_sale_voids v WHERE v.sale_id=x.id)", "").replace(
                    "AND NOT EXISTS (SELECT 1 FROM mezon_sale_voids v WHERE v.sale_id=r.sale_id)", ""), sid)
    out = []
    for r in rows:
        if (r["balance"] or 0) < min_amount:
            continue
        if search and search.lower() not in (r["name"] or "").lower() and search not in (r["phone"] or ""):
            continue
        out.append({"id": r["id"], "ism": r["name"], "telefon": r["phone"], "tel_normal": norm_phone(r["phone"]),
                    "qarz": round(r["balance"]), "dokon": r["store_name"],
                    "oxirgi_qarz_xarid": str(r["last_debt_sale"] or "")[:10], "oxirgi_tolov": str(r["last_payment"] or "")[:10]})
    out.sort(key=lambda d: -d["qarz"])
    return out[:limit]


# ---------------- ElevenLabs agent ----------------
async def _el(method, path, **kw):
    async with aiohttp.ClientSession() as s:
        async with s.request(method, API + path, headers={"xi-api-key": KEY}, timeout=aiohttp.ClientTimeout(total=120), **kw) as r:
            if r.content_type == "application/json":
                data = await r.json()
            else:
                data = await r.read()
            if r.status >= 300:
                raise RuntimeError(f"ElevenLabs {r.status}: {str(data)[:400]}")
            return data


async def agent_id() -> str:
    aid = os.getenv("ELEVENLABS_AGENT_ID") or _state().get("agent_id")
    if aid:
        return aid
    if not KEY or not VOICE:
        raise RuntimeError("ELEVENLABS_API_KEY va ELEVENLABS_VOICE_ID kerak")
    body = {"name": "Mezon — qarz eslatuvchi",
            "conversation_config": {
                "agent": {"first_message": FIRST_MSG, "language": "uz",
                          "prompt": {"prompt": AGENT_PROMPT},
                          "dynamic_variables": {"dynamic_variable_placeholders": {
                              "customer_name": "Mijoz", "store_name": "Mezon", "debt_amount": "0", "last_purchase": "-"}}},
                "tts": {"voice_id": VOICE, "model_id": "eleven_v4_turbo"},
                "conversation": {"max_duration_seconds": 180}}}
    try:
        data = await _el("POST", "/v1/convai/agents/create", json=body)
    except RuntimeError as e:
        if "422" not in str(e):
            raise
        log.warning("agent create with uz failed, retrying without language: %s", e)
        body["conversation_config"]["agent"].pop("language")
        body["conversation_config"]["agent"].pop("dynamic_variables")
        data = await _el("POST", "/v1/convai/agents/create", json=body)
    st = _state(); st["agent_id"] = data["agent_id"]; _save(st)
    log.info("ElevenLabs agent yaratildi: %s", data["agent_id"])
    return data["agent_id"]


async def call(phone: str, name: str, debt: float, store_name: str = "Mezon", last_purchase: str = "") -> dict:
    to = norm_phone(phone)
    if not to:
        raise RuntimeError(f"Telefon raqam noto'g'ri: {phone}")
    if not PHONE_ID:
        raise RuntimeError("ELEVENLABS_PHONE_NUMBER_ID yo'q: ElevenLabs → Phone Numbers'ga Twilio/SIP raqam import qiling "
                           "va uning ID sini Railway o'zgaruvchisiga yozing")
    aid = await agent_id()
    body = {"agent_id": aid, "agent_phone_number_id": PHONE_ID, "to_number": to,
            "conversation_initiation_client_data": {"dynamic_variables": {
                "customer_name": name, "store_name": store_name, "debt_amount": fmt(debt), "last_purchase": last_purchase or "-"}}}
    path = "/v1/convai/sip-trunk/outbound-call" if PROVIDER == "sip" else "/v1/convai/twilio/outbound-call"
    data = await _el("POST", path, json=body)
    conv = data.get("conversation_id")
    if conv:
        asyncio.create_task(_watch(conv, name, to, debt))
    return {"ok": data.get("success", True), "conversation_id": conv, "xabar": data.get("message", "")}


async def _watch(conv: str, name: str, phone: str, debt: float):
    """Wait for the call to finish, then send summary + transcript + recording to the report chat."""
    info = None
    for _ in range(90):  # up to ~22 min
        await asyncio.sleep(15)
        try:
            info = await _el("GET", f"/v1/convai/conversations/{conv}")
        except Exception as e:
            log.warning("poll %s: %s", conv, e)
            continue
        if info.get("status") in ("done", "failed"):
            break
    if not info:
        return
    an = info.get("analysis") or {}
    dur = (info.get("metadata") or {}).get("call_duration_secs") or 0
    ok = {"success": "✅", "failure": "❌"}.get(an.get("call_successful"), "☑️")
    lines = [f"📞 {ok} <b>{html.escape(name)}</b> ({phone}) — qarz {fmt(debt)} so'm",
             f"⏱ {int(dur) // 60}:{int(dur) % 60:02d}  •  holat: {info.get('status')}"]
    if an.get("transcript_summary"):
        lines.append(f"\n📝 {html.escape(an['transcript_summary'])}")
    tr = [f"{'🤖' if t.get('role') == 'agent' else '👤'} {html.escape(t.get('message'))}" for t in info.get("transcript", []) if t.get("message")]
    if tr:
        lines.append("\n" + "\n".join(tr)[:2500])
    audio = None
    if info.get("has_audio"):
        try:
            data = await _el("GET", f"/v1/convai/conversations/{conv}/audio")
            audio = STATE.parent / f"qongiroq_{conv}.mp3"
            audio.write_bytes(data)
        except Exception as e:
            log.warning("audio %s: %s", conv, e)
    if report_hook:
        await report_hook("\n".join(lines), audio)


async def call_many(items: list[dict]) -> str:
    if ready_problem():
        return ready_problem()
    sem = asyncio.Semaphore(MAX_PARALLEL)
    res = {"ok": 0, "xato": []}

    async def one(d):
        async with sem:
            try:
                await call(d["telefon"], d["ism"], d["qarz"], d.get("dokon", "Mezon"), d.get("oxirgi_qarz_xarid", ""))
                res["ok"] += 1
                await asyncio.sleep(40)  # leave the line to the call before the next one
            except Exception as e:
                res["xato"].append(f"{d['ism']}: {e}")

    await asyncio.gather(*(one(d) for d in items))
    return f"{res['ok']} ta qo'ng'iroq boshlandi." + (("\nXatolar:\n" + "\n".join(res["xato"][:20])) if res["xato"] else "")

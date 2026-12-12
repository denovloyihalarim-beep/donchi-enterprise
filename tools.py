"""Agentning maxsus vositalari: ElevenLabs ovoz (TTS), reklama video yig'ish, Telegram'ga fayl yuborish."""
import asyncio
import os
import sys
import time
from pathlib import Path

import aiohttp
from claude_agent_sdk import tool, create_sdk_mcp_server

ROOT = Path(__file__).resolve().parent
OUT = Path(os.getenv("OUTPUT_DIR", ROOT / "natijalar")).resolve()
OUT.mkdir(parents=True, exist_ok=True)

ELEVEN_KEY = os.getenv("ELEVENLABS_API_KEY", "")
ELEVEN_VOICE = os.getenv("ELEVENLABS_VOICE_ID", "")
ELEVEN_MODEL = os.getenv("ELEVENLABS_MODEL", "eleven_v4")
ELEVEN_STT_MODEL = os.getenv("ELEVENLABS_STT_MODEL", "scribe_v1")

# bot.py sets this to a coroutine(path, caption) that delivers a file to the owner
send_file_hook = None


def _ok(text):
    return {"content": [{"type": "text", "text": text}]}


def _err(text):
    return {"content": [{"type": "text", "text": "XATO: " + text}], "is_error": True}


async def eleven_tts(text: str, out_path: Path, voice_id: str = "") -> Path:
    voice = voice_id or ELEVEN_VOICE
    if not ELEVEN_KEY or not voice:
        raise RuntimeError(".env faylida ELEVENLABS_API_KEY va ELEVENLABS_VOICE_ID to'ldirilmagan")
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_128"
    body = {"text": text, "model_id": ELEVEN_MODEL}
    async with aiohttp.ClientSession() as s:
        async with s.post(url, json=body, headers={"xi-api-key": ELEVEN_KEY}, timeout=aiohttp.ClientTimeout(total=300)) as r:
            if r.status != 200:
                raise RuntimeError(f"ElevenLabs {r.status}: {(await r.text())[:400]}")
            out_path.write_bytes(await r.read())
    return out_path


async def eleven_stt(audio_path: Path) -> str:
    if not ELEVEN_KEY:
        raise RuntimeError("ELEVENLABS_API_KEY yo'q — ovozli xabarni matnga aylantirib bo'lmaydi")
    form = aiohttp.FormData()
    form.add_field("model_id", ELEVEN_STT_MODEL)
    form.add_field("file", audio_path.read_bytes(), filename=audio_path.name, content_type="audio/ogg")
    async with aiohttp.ClientSession() as s:
        async with s.post("https://api.elevenlabs.io/v1/speech-to-text", data=form, headers={"xi-api-key": ELEVEN_KEY},
                          timeout=aiohttp.ClientTimeout(total=300)) as r:
            if r.status != 200:
                raise RuntimeError(f"ElevenLabs STT {r.status}: {(await r.text())[:300]}")
            return (await r.json()).get("text", "").strip()


@tool("ovoz_yarat",
      "ElevenLabs bilan matndan professional ovoz (MP3) yaratadi. Reklama uchun 7 gapni ' ... ' bilan ajratib bering. "
      "Hissiyot teglari ishlaydi: [excited], [confident], [curious]. Natija faylining yo'lini qaytaradi.",
      {"text": str, "fayl_nomi": str})
async def ovoz_yarat(args):
    try:
        name = Path(args.get("fayl_nomi") or f"ovoz_{int(time.time())}").stem + ".mp3"
        p = await eleven_tts(args["text"], OUT / name)
        return _ok(f"Ovoz tayyor: {p}")
    except Exception as e:
        return _err(str(e))


@tool("reklama_video",
      "Mezon reklama videosini yig'adi (1080x1920, ~34 s). config — reklama/config_uz.json yoki config_ru.json asosida "
      "tayyorlangan JSON fayl yo'li. ovoz — ovoz_yarat bergan MP3 yo'li (ixtiyoriy). faqat_kadrlar=true bo'lsa "
      "faqat tekshirish kadrlarini chiqaradi. ~2-4 daqiqa ishlaydi. Natija MP4 yo'lini qaytaradi.",
      {"config": str, "ovoz": str, "fayl_nomi": str, "faqat_kadrlar": bool})
async def reklama_video(args):
    cfg = Path(args["config"]).expanduser().resolve()
    if not cfg.exists():
        return _err(f"config topilmadi: {cfg}")
    name = Path(args.get("fayl_nomi") or f"Mezon_reklama_{int(time.time())}").stem + ".mp4"
    out = OUT / name
    work = OUT / ("_ish_" + out.stem)
    cmd = [sys.executable, str(ROOT / "reklama" / "make.py"), str(cfg), str(out), "--work", str(work)]
    if args.get("ovoz"):
        cmd += ["--voice", str(Path(args["ovoz"]).expanduser().resolve())]
    if args.get("faqat_kadrlar"):
        cmd.append("--stills")
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    log = (await proc.communicate())[0].decode(errors="replace")
    if proc.returncode != 0:
        return _err(log[-1500:])
    if args.get("faqat_kadrlar"):
        stills = sorted(str(p) for p in work.glob("still_*.jpg"))
        return _ok("Kadrlar (Read bilan ko'ring):\n" + "\n".join(stills))
    return _ok(f"Video tayyor: {out}\n{log[-600:]}")


@tool("telegramga_yubor",
      "Faylni (video, audio, rasm, hujjat) egasiga Telegram'da yuboradi. Tayyor natijani har doim shu bilan yuboring.",
      {"yol": str, "izoh": str})
async def telegramga_yubor(args):
    p = Path(args["yol"]).expanduser().resolve()
    if not p.exists():
        return _err(f"fayl topilmadi: {p}")
    if p.stat().st_size > 49 * 1024 * 1024:
        return _err("Fayl 50 MB dan katta — Telegram bot yubora olmaydi")
    await send_file_hook(p, args.get("izoh", ""))
    return _ok(f"Yuborildi: {p.name}")


import json as _json
import calls


@tool("dokonlar", "Mezon bazasidagi do'konlar (store) ro'yxati: id, nomi, mijozlar soni.", {})
async def dokonlar(args):
    try:
        return _ok(_json.dumps(await calls.stores(), ensure_ascii=False, default=str))
    except Exception as e:
        return _err(str(e))


@tool("qarzdorlar",
      "Mezon bazasidan (faqat o'qish) qarzdorlar ro'yxati, eng katta qarzdan boshlab: ism, telefon, qarz, oxirgi qarz xarid, "
      "oxirgi to'lov. min_summa — so'mda, limit — nechta, qidiruv — ism yoki telefon bo'lagi, store_id — bo'sh = asosiy do'kon.",
      {"min_summa": float, "limit": int, "qidiruv": str, "store_id": str})
async def qarzdorlar(args):
    try:
        rows = await calls.debtors(args.get("min_summa") or 1, args.get("limit") or 50, args.get("qidiruv") or "", args.get("store_id") or "")
        total = sum(r["qarz"] for r in rows)
        return _ok(f"{len(rows)} ta qarzdor, jami {calls.fmt(total)} so'm\n" + _json.dumps(rows, ensure_ascii=False))
    except Exception as e:
        return _err(str(e))


@tool("qongiroq_qil",
      "BITTA qarzdorga REAL telefon qo'ng'irog'i (ElevenLabs AI agent, o'zbekcha). Suhbat tugagach xulosa, matn va audio "
      "yozuv Telegram hisobot guruhiga avtomatik keladi. Pulli va real odamga ketadi — faqat egasi so'raganda.",
      {"telefon": str, "ism": str, "qarz": float, "dokon": str})
async def qongiroq_qil(args):
    try:
        r = await calls.call(args["telefon"], args["ism"], args["qarz"], args.get("dokon") or "Mezon")
        return _ok(f"Qo'ng'iroq boshlandi: {r}. Natija tugagach hisobot guruhiga keladi.")
    except Exception as e:
        return _err(str(e))


@tool("qarzdorlarga_qongiroq",
      "Ko'p qarzdorga navbat bilan REAL qo'ng'iroq (fon rejimida, bir vaqtda 2 tadan). min_summa dan katta qarzlilar, "
      "limit tagacha. Darhol qaytadi; har bir suhbat natijasi hisobot guruhiga keladi. Faqat egasi aniq so'raganda.",
      {"min_summa": float, "limit": int, "store_id": str})
async def qarzdorlarga_qongiroq(args):
    try:
        if calls.ready_problem():
            return _err(calls.ready_problem())
        rows = await calls.debtors(args.get("min_summa") or 1, args.get("limit") or 20, "", args.get("store_id") or "")
        rows = [r for r in rows if r["tel_normal"]]
        if not rows:
            return _ok("Telefoni to'g'ri qarzdor topilmadi.")
        import asyncio as _a

        async def bg():
            msg = await calls.call_many(rows)
            if calls.report_hook:
                await calls.report_hook("📋 Navbatdagi qo'ng'iroqlar yakunlandi: " + msg, None)
        _a.create_task(bg())
        return _ok(f"{len(rows)} ta qarzdorga qo'ng'iroq navbati boshlandi (jami {calls.fmt(sum(r['qarz'] for r in rows))} so'm).")
    except Exception as e:
        return _err(str(e))


import sms


@tool("sms_yubor", "BITTA raqamga SMS (Eskiz.uz). Real odamga ketadi — faqat egasi so'raganda.",
      {"telefon": str, "matn": str})
async def sms_yubor(args):
    try:
        return _ok(f"SMS yuborildi: {await sms.send(args['telefon'], args['matn'])}")
    except Exception as e:
        return _err(str(e))


@tool("qarzdorlarga_sms",
      "Qarzdorlarga tasdiqlangan shablon bo'yicha qarz eslatma SMS (bugun yuborilganlarni o'tkazib yuboradi). "
      "min_summa dan katta qarzlilar, limit tagacha. Faqat egasi aniq so'raganda.",
      {"min_summa": float, "limit": int, "store_id": str})
async def qarzdorlarga_sms(args):
    try:
        if sms.ready_problem():
            return _err(sms.ready_problem())
        rows = await calls.debtors(args.get("min_summa") or 1, args.get("limit") or 50, "", args.get("store_id") or "")
        rows = [r for r in rows if r["tel_normal"]]
        rep = await sms.send_many(rows)
        if calls.report_hook:
            await calls.report_hook(rep, None)
        return _ok(rep)
    except Exception as e:
        return _err(str(e))


server = create_sdk_mcp_server("mezon", tools=[ovoz_yarat, reklama_video, telegramga_yubor, dokonlar, qarzdorlar,
                                                qongiroq_qil, qarzdorlarga_qongiroq, sms_yubor, qarzdorlarga_sms])
# own read-only / content tools run without asking; real phone calls always ask the owner first
SAFE_TOOLS = {"mcp__mezon__ovoz_yarat", "mcp__mezon__reklama_video", "mcp__mezon__telegramga_yubor",
              "mcp__mezon__dokonlar", "mcp__mezon__qarzdorlar"}
CALL_TOOLS = {"mcp__mezon__qongiroq_qil", "mcp__mezon__qarzdorlarga_qongiroq", "mcp__mezon__sms_yubor",
              "mcp__mezon__qarzdorlarga_sms"}

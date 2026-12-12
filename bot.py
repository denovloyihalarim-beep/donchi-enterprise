"""Mezon Agent — Telegram orqali boshqariladigan, notebukda ishlaydigan Claude agenti."""
import asyncio
import html
import logging
import os
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import (BotCommand, CallbackQuery, FSInputFile, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)
from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, PermissionResultAllow,
                              PermissionResultDeny, ResultMessage, TextBlock, ToolUseBlock)

import calls
import sms
import tools

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("mezon-agent")

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
OWNER_ID = int(os.environ["OWNER_ID"])
WORK_DIR = Path(os.getenv("WORK_DIR", Path.home())).expanduser().resolve()
MODEL = os.getenv("CLAUDE_MODEL") or None
ROOT = Path(__file__).resolve().parent
REPORT_CHAT = int(os.getenv("REPORT_CHAT_ID") or OWNER_ID)
AUTO_CALL_TIME = os.getenv("AUTO_CALL_TIME", "")  # "10:00" (Toshkent vaqti) — har kuni qarzdorlar hisoboti + tugma
AUTO_CALL_MIN = float(os.getenv("AUTO_CALL_MIN", "100000"))
AUTO_CALL_LIMIT = int(os.getenv("AUTO_CALL_LIMIT", "30"))
INBOX = tools.OUT / "kelgan_fayllar"
INBOX.mkdir(parents=True, exist_ok=True)

# Read-only and own tools run without asking; anything that changes the computer asks first.
AUTO_ALLOW = {"Read", "Glob", "Grep", "LS", "WebSearch", "WebFetch", "TodoWrite", "Task", "Skill"} | tools.SAFE_TOOLS

SYSTEM = f"""Sen "Mezon Agent"san — egasining shaxsiy AI yordamchisi. U bilan Telegram orqali gaplashasan va uning
notebukida ishlaysan (fayllar, terminal, internet). Egang — Mezon biznes boshqaruv platformasi (sotuv, ombor, qarz
daftari, hisobotlar; barcha turdagi do'konlar uchun; sayt mezon.mexriddin.online) egasi. Kontaktlar: +998 91 910 26 22,
Telegram @oybek_coders.

Qoidalar:
- Doim o'zbek tilida (lotin), qisqa va aniq javob ber. Telegram uchun yoz: oddiy matn, kerak bo'lsa ro'yxat; jadval ishlatma.
- Ishni oxirigacha o'zing bajar, faqat haqiqatan sening qo'lingdan kelmaydigan narsani so'ra.
- Tayyor fayllarni (video, audio, hujjat, rasm) mcp__mezon__telegramga_yubor bilan yubor — egang faqat Telegram'ni ko'radi.
- Natijalar papkasi: {tools.OUT}. Egangdan kelgan fayllar: {INBOX}.
- Fayllarni o'chirish, pul to'lash, kimgadir xabar/xat yuborish kabi qaytarib bo'lmaydigan ishlardan oldin egangdan so'ra.

Mezon reklama videosi so'ralsa:
1. {ROOT / 'reklama'} dagi config_uz.json (yoki ruscha uchun config_ru.json) ni o'qi, nusxasini {tools.OUT} ga yangi nom
   bilan yoz va matnlarni so'rovga moslab o'zgartir (durations ni qisqartirma; 7 ta voiceover gapi sahnalarga mos va qisqa).
2. mcp__mezon__reklama_video faqat_kadrlar=true bilan kadrlarni chiqar va Read bilan ko'rib, matn sig'ganini tekshir.
3. 7 voiceover gapini ' ... ' bilan birlashtirib mcp__mezon__ovoz_yarat bilan ovoz yarat (hissiyot teglari: [excited] va h.k.).
4. mcp__mezon__reklama_video ni config va ovoz bilan ishga tushir, so'ng videoni telegramga_yubor bilan yubor.

Qarzdorlar va qo'ng'iroqlar:
- Qarz ma'lumoti Mezon bazasidan: mcp__mezon__qarzdorlar (faqat o'qish). Bazaga hech qachon yozma.
- SMS eslatma: mcp__mezon__qarzdorlarga_sms (tasdiqlangan shablon) yoki sms_yubor. Eskiz faqat kabinetda tasdiqlangan
  shablonga mos matnni yuboradi — o'zingdan yangi matn to'qima, sms_yubor uchun ham shablon matnidan foydalan.
- mcp__mezon__qongiroq_qil / qarzdorlarga_qongiroq REAL odamlarga, pulli qo'ng'iroq qiladi — faqat egang aniq so'raganda,
  oldin kimga, nechta va jami qancha ekanini aytib ber. Natijalar hisobot guruhiga avtomatik keladi.
"""


class Agent:
    def __init__(self):
        self.client: ClaudeSDKClient | None = None
        self.lock = asyncio.Lock()
        self.auto = False
        self.cwd = WORK_DIR
        self.pending: dict[str, asyncio.Future] = {}
        self.bot: Bot | None = None
        self.cost = 0.0

    async def ensure(self):
        if self.client:
            return self.client
        opts = ClaudeAgentOptions(
            system_prompt={"type": "preset", "preset": "claude_code", "append": SYSTEM},
            mcp_servers={"mezon": tools.server},
            cwd=str(self.cwd),
            add_dirs=[str(tools.OUT), str(ROOT / "reklama")],
            can_use_tool=self.ask_permission,
            model=MODEL,
            setting_sources=["user", "project"],
        )
        self.client = ClaudeSDKClient(options=opts)
        await self.client.connect()
        return self.client

    async def reset(self):
        if self.client:
            try:
                await self.client.disconnect()
            except Exception:
                pass
        self.client = None

    async def ask_permission(self, name, inp, ctx):
        # real phone calls always need the owner's tap, even in /auto mode
        if name not in tools.CALL_TOOLS and (name in AUTO_ALLOW or self.auto):
            return PermissionResultAllow()
        key = f"{int(time.time() * 1000)}"
        fut = asyncio.get_running_loop().create_future()
        self.pending[key] = fut
        if name == "mcp__mezon__qongiroq_qil":
            detail = f"📞 {inp.get('ism')} {inp.get('telefon')} — qarz {calls.fmt(inp.get('qarz') or 0)} so'm"
        elif name == "mcp__mezon__qarzdorlarga_sms":
            detail = f"✉️ {inp.get('limit') or 50} tagacha qarzdorga SMS, qarzi {calls.fmt(inp.get('min_summa') or 1)} so'mdan katta"
        elif name == "mcp__mezon__sms_yubor":
            detail = f"✉️ {inp.get('telefon')}: {inp.get('matn')}"
        elif name == "mcp__mezon__qarzdorlarga_qongiroq":
            detail = f"📞 {inp.get('limit') or 20} tagacha qarzdorga, qarzi {calls.fmt(inp.get('min_summa') or 1)} so'mdan katta"
        else:
            detail = inp.get("command") or inp.get("file_path") or inp.get("url") or str(inp)[:300]
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Ruxsat", callback_data=f"ok:{key}"),
            InlineKeyboardButton(text="❌ Rad", callback_data=f"no:{key}"),
        ], [InlineKeyboardButton(text="⚡ Bu suhbatda hammasiga ruxsat", callback_data=f"all:{key}")]])
        await self.bot.send_message(OWNER_ID, f"🔐 <b>Ruxsat kerak:</b> {html.escape(name)}\n<code>{html.escape(detail[:1500])}</code>",
                                    reply_markup=kb, parse_mode="HTML")
        try:
            ans = await asyncio.wait_for(fut, timeout=900)
        except asyncio.TimeoutError:
            ans = "no"
        finally:
            self.pending.pop(key, None)
        if ans == "all":
            self.auto = True
        if ans in ("ok", "all"):
            return PermissionResultAllow()
        return PermissionResultDeny(message="Egasi rad etdi. Boshqa yo'l bilan qil yoki nima qilishni so'ra.")


agent = Agent()
router = Router()


def owner_only(m) -> bool:
    return m.from_user and m.from_user.id == OWNER_ID


async def send_long(bot: Bot, text: str):
    text = text.strip()
    while text:
        part, text = text[:4000], text[4000:]
        await bot.send_message(OWNER_ID, part)


async def run_task(bot: Bot, prompt: str):
    if agent.lock.locked():
        await bot.send_message(OWNER_ID, "⏳ Oldingi ish davom etyapti. Tugashini kuting yoki /stop bosing.")
        return
    async with agent.lock:
        status = await bot.send_message(OWNER_ID, "🤖 Ishlayapman...")
        steps: list[str] = []
        last_edit = 0.0
        final_text = ""
        try:
            client = await agent.ensure()
            await client.query(prompt)
            async for msg in client.receive_response():
                if isinstance(msg, AssistantMessage):
                    for b in msg.content:
                        if isinstance(b, TextBlock) and b.text.strip():
                            final_text = b.text
                        elif isinstance(b, ToolUseBlock):
                            d = b.input.get("command") or b.input.get("file_path") or b.input.get("query") or b.input.get("url") or ""
                            steps.append(f"• {b.name.replace('mcp__mezon__', '')} {str(d)[:70]}")
                            if time.time() - last_edit > 2:
                                last_edit = time.time()
                                try:
                                    await status.edit_text("🤖 Ishlayapman...\n" + "\n".join(steps[-8:]))
                                except Exception:
                                    pass
                elif isinstance(msg, ResultMessage):
                    agent.cost += msg.total_cost_usd or 0
                    if msg.result:
                        final_text = msg.result
            try:
                await status.edit_text(f"✅ Tayyor — {len(steps)} qadam" + (f", ${agent.cost:.2f} jami" if agent.cost else ""))
            except Exception:
                pass
            await send_long(bot, final_text or "Tayyor.")
        except Exception as e:
            log.exception("agent error")
            await bot.send_message(OWNER_ID, f"⚠️ Xato: {html.escape(str(e))[:1500]}")
            await agent.reset()


@router.message(Command("start"))
async def cmd_start(m: Message):
    if not owner_only(m):
        await m.answer("Bu shaxsiy bot.")
        return
    await m.answer(
        "Salom! Men Mezon Agent — notebukingizda ishlayman.\n\n"
        "Yozing yoki ovozli xabar yuboring, masalan:\n"
        "• Mezon uchun ruscha reklama video qil\n"
        "• Ish stolidagi fayllarni tartibla\n"
        "• donchi-enterprise loyihasida xatoni top\n\n"
        "/new — yangi suhbat\n/stop — joriy ishni to'xtatish\n/auto — ruxsat so'ramasdan ishlash (yoq/o'chir)\n"
        "/papka YO'L — ishchi papkani almashtirish\n/holat — holat\n/qarzdorlar — qarzdorlar va qo'ng'iroq tugmasi")


@router.message(Command("new"))
async def cmd_new(m: Message):
    if not owner_only(m):
        return
    await agent.reset()
    agent.auto = False
    await m.answer("🆕 Yangi suhbat boshlandi.")


@router.message(Command("stop"))
async def cmd_stop(m: Message):
    if not owner_only(m):
        return
    for f in list(agent.pending.values()):
        if not f.done():
            f.set_result("no")
    if agent.client:
        try:
            await agent.client.interrupt()
        except Exception:
            await agent.reset()
    await m.answer("⏹ To'xtatildi.")


@router.message(Command("auto"))
async def cmd_auto(m: Message):
    if not owner_only(m):
        return
    agent.auto = not agent.auto
    await m.answer("⚡ Avto-rejim YOQILDI: agent ruxsat so'ramasdan ishlaydi." if agent.auto
                   else "🔐 Avto-rejim o'chirildi: o'zgartirishlardan oldin ruxsat so'rayman.")


@router.message(Command("papka"))
async def cmd_papka(m: Message, command: CommandObject):
    if not owner_only(m):
        return
    p = Path((command.args or "").strip() or str(Path.home())).expanduser().resolve()
    if not p.is_dir():
        await m.answer(f"Papka topilmadi: {p}")
        return
    agent.cwd = p
    await agent.reset()
    await m.answer(f"📁 Ishchi papka: {p}\n(yangi suhbat boshlandi)")


@router.message(Command("holat"))
async def cmd_holat(m: Message):
    if not owner_only(m):
        return
    await m.answer(f"📁 Papka: {agent.cwd}\n⚡ Avto: {'ha' if agent.auto else 'yoq'}\n"
                   f"⏳ Band: {'ha' if agent.lock.locked() else 'yoq'}\n💰 Sarf: ${agent.cost:.2f}\n📦 Natijalar: {tools.OUT}")


@router.callback_query(F.data.regexp(r"^(ok|no|all):"))
async def on_perm(c: CallbackQuery):
    if c.from_user.id != OWNER_ID:
        return
    ans, key = c.data.split(":", 1)
    fut = agent.pending.get(key)
    if fut and not fut.done():
        fut.set_result(ans)
    label = {"ok": "✅ Ruxsat berildi", "no": "❌ Rad etildi", "all": "⚡ Hammasiga ruxsat"}[ans]
    try:
        await c.message.edit_text(c.message.html_text + f"\n\n{label}", parse_mode="HTML")
    except Exception:
        pass
    await c.answer()


@router.message(Command("qarzdorlar"))
async def cmd_qarz(m: Message):
    if not owner_only(m):
        return
    try:
        rows = await calls.debtors(1, 2000)
    except Exception as e:
        await m.answer(f"⚠️ Bazaga ulanib bo'lmadi: {e}")
        return
    total = sum(r["qarz"] for r in rows)
    no_phone = sum(1 for r in rows if not r["tel_normal"])
    lines = [f"💰 <b>{len(rows)} ta qarzdor</b>, jami <b>{calls.fmt(total)} so'm</b>"
             + (f"\n⚠️ {no_phone} tasining telefoni yo'q/noto'g'ri" if no_phone else ""), ""]
    for i, r in enumerate(rows[:20], 1):
        lines.append(f"{i}. {html.escape(r['ism'])} — {calls.fmt(r['qarz'])} so'm  {r['telefon'] or '—'}")
    with_phone = len(rows) - no_phone
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"✉️ Hammasiga SMS ({with_phone} ta)", callback_data="smsall")],
        [InlineKeyboardButton(text=f"📞 Eng kattalariga qo'ng'iroq ({min(AUTO_CALL_LIMIT, with_phone)} ta)", callback_data="callall")]])
    await m.answer("\n".join(lines), parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "smsall")
async def on_smsall(c: CallbackQuery):
    if c.from_user.id != OWNER_ID:
        return
    await c.answer()
    if sms.ready_problem():
        await c.message.answer("⚠️ " + sms.ready_problem())
        return
    rows = [r for r in await calls.debtors(1, 5000) if r["tel_normal"]]
    sample = sms.render(rows[0]) if rows else ""
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=f"✅ Ha, {len(rows)} taga yubor", callback_data="smsall_yes"),
                                                InlineKeyboardButton(text="❌ Yo'q", callback_data="callall_no")]])
    await c.message.answer(f"{len(rows)} ta qarzdorga SMS ketadi. Namuna:\n\n<i>{html.escape(sample)}</i>\n\nYuboraymi?",
                           parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "smsall_yes")
async def on_smsall_yes(c: CallbackQuery):
    if c.from_user.id != OWNER_ID:
        return
    await c.answer()
    rows = [r for r in await calls.debtors(1, 5000) if r["tel_normal"]]
    await c.message.edit_text(f"✉️ {len(rows)} ta SMS yuborilmoqda...")

    async def bg():
        try:
            rep = await sms.send_many(rows)
        except Exception as e:
            rep = f"⚠️ SMS xato: {e}"
        await calls.report_hook(html.escape(rep), None)
    asyncio.create_task(bg())


@router.callback_query(F.data == "callall")
async def on_callall(c: CallbackQuery):
    if c.from_user.id != OWNER_ID:
        return
    await c.answer()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Ha, qo'ng'iroq qil", callback_data="callall_yes"),
                                                InlineKeyboardButton(text="❌ Yo'q", callback_data="callall_no")]])
    await c.message.answer(f"Rostdan ham qarzi {calls.fmt(AUTO_CALL_MIN)} so'mdan katta {AUTO_CALL_LIMIT} tagacha mijozga "
                           "REAL qo'ng'iroq qilaymi?", reply_markup=kb)


@router.callback_query(F.data.in_({"callall_yes", "callall_no"}))
async def on_callall_confirm(c: CallbackQuery):
    if c.from_user.id != OWNER_ID:
        return
    await c.answer()
    if c.data == "callall_no":
        await c.message.edit_text("Bekor qilindi.")
        return
    if calls.ready_problem():
        await c.message.edit_text("⚠️ " + calls.ready_problem())
        return
    rows = [r for r in await calls.debtors(AUTO_CALL_MIN, AUTO_CALL_LIMIT) if r["tel_normal"]]
    await c.message.edit_text(f"📞 {len(rows)} ta qo'ng'iroq navbatga qo'yildi. Natijalar hisobot guruhiga keladi.")

    async def bg():
        try:
            msg = await calls.call_many(rows)
        except Exception as e:
            msg = f"xato: {e}"
        await calls.report_hook("📋 Qo'ng'iroqlar yakunlandi: " + msg, None)
    asyncio.create_task(bg())


async def daily_report(bot: Bot):
    """Every day at AUTO_CALL_TIME (Tashkent): debt summary to the owner with a call button."""
    import datetime as dt
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Asia/Tashkent")
    hh, mm = map(int, AUTO_CALL_TIME.split(":"))
    while True:
        now = dt.datetime.now(tz)
        nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if nxt <= now:
            nxt += dt.timedelta(days=1)
        await asyncio.sleep((nxt - now).total_seconds())
        try:
            rows = await calls.debtors(AUTO_CALL_MIN, 2000)
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                text=f"📞 Qo'ng'iroq qilish ({min(AUTO_CALL_LIMIT, len(rows))} ta)", callback_data="callall")]])
            await bot.send_message(OWNER_ID, f"☀️ Bugungi qarzlar: {len(rows)} ta mijozning qarzi {calls.fmt(AUTO_CALL_MIN)} "
                                   f"so'mdan katta, jami {calls.fmt(sum(r['qarz'] for r in rows))} so'm.", reply_markup=kb)
        except Exception as e:
            log.warning("daily report: %s", e)


@router.message(F.voice | F.audio)
async def on_voice(m: Message, bot: Bot):
    if not owner_only(m):
        return
    f = m.voice or m.audio
    path = INBOX / f"ovozli_{int(time.time())}.ogg"
    await bot.download(f, destination=path)
    try:
        text = await tools.eleven_stt(path)
    except Exception as e:
        await m.answer(f"⚠️ Ovozni tushunolmadim: {e}")
        return
    await m.answer(f"🎤 <i>{html.escape(text)}</i>", parse_mode="HTML")
    asyncio.create_task(run_task(bot, text))


@router.message(F.document | F.photo | F.video)
async def on_file(m: Message, bot: Bot):
    if not owner_only(m):
        return
    if m.photo:
        obj, name = m.photo[-1], f"rasm_{int(time.time())}.jpg"
    elif m.video:
        obj, name = m.video, m.video.file_name or f"video_{int(time.time())}.mp4"
    else:
        obj, name = m.document, m.document.file_name or f"fayl_{int(time.time())}"
    path = INBOX / name
    await bot.download(obj, destination=path)
    prompt = f"Egang fayl yubordi: {path}\n" + (m.caption or "Faylni ko'rib chiq va nima qilish kerakligini so'ra.")
    asyncio.create_task(run_task(bot, prompt))


@router.message(F.text)
async def on_text(m: Message, bot: Bot):
    if not owner_only(m):
        await m.answer("Bu shaxsiy bot.")
        return
    asyncio.create_task(run_task(bot, m.text))


async def main():
    bot = Bot(TOKEN)
    agent.bot = bot

    async def send_file(p: Path, caption: str):
        f = FSInputFile(p)
        ext = p.suffix.lower()
        cap = caption[:1000] or None
        if ext in (".mp4", ".mov", ".webm"):
            await bot.send_video(OWNER_ID, f, caption=cap, supports_streaming=True)
        elif ext in (".mp3", ".wav", ".m4a", ".ogg"):
            await bot.send_audio(OWNER_ID, f, caption=cap)
        elif ext in (".jpg", ".jpeg", ".png", ".webp"):
            await bot.send_photo(OWNER_ID, f, caption=cap)
        else:
            await bot.send_document(OWNER_ID, f, caption=cap)

    tools.send_file_hook = send_file

    async def report(text: str, audio):
        for chunk in [text[i:i + 4000] for i in range(0, len(text), 4000)] or [""]:
            await bot.send_message(REPORT_CHAT, chunk, parse_mode="HTML")
        if audio:
            await bot.send_audio(REPORT_CHAT, FSInputFile(audio), caption="🎧 Suhbat yozuvi")

    calls.report_hook = report
    if AUTO_CALL_TIME:
        asyncio.create_task(daily_report(bot))
    await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in [
        ("new", "Yangi suhbat"), ("stop", "Ishni to'xtatish"), ("auto", "Avto-rejim"), ("papka", "Ishchi papka"), ("holat", "Holat"), ("qarzdorlar", "Qarzdorlar ro'yxati")]])
    dp = Dispatcher()
    dp.include_router(router)
    log.info("Mezon Agent ishga tushdi. Papka: %s", WORK_DIR)
    await bot.send_message(OWNER_ID, "🟢 Mezon Agent ishga tushdi. Yozing!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

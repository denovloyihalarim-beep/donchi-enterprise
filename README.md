# Mezon Agent — Telegram orqali boshqariladigan AI agent

Telegram'dan yozasiz yoki ovozli xabar yuborasiz, agent **notebukingizda** ishni bajaradi va natijani Telegram'ga yuboradi.
Ichida Claude (Anthropic) ishlaydi: fayllar bilan ishlaydi, terminal buyruqlarini bajaradi, internetdan qidiradi, kod yozadi.

**Nimalar qila oladi:**
- 🎬 Mezon reklama videosi: "ruscha reklama qil" → matn, ElevenLabs ovozi, animatsiya → tayyor MP4 Telegram'da
- 🎤 Ovozli xabarlarni tushunadi (o'zbekcha/ruscha, ElevenLabs Scribe orqali)
- 💻 Notebukda ishlar: fayllarni topish/tartiblash, loyihalardagi kodni o'zgartirish, skript ishga tushirish
- 📎 Fayl/rasm yuborsangiz — o'qiydi va ishlaydi
- 🔐 Xavfsizlik: faqat sizning Telegram ID'ingizga javob beradi; o'zgartiruvchi har bir amal (terminal, fayl yozish) oldidan
  "✅ Ruxsat / ❌ Rad" tugmasi bilan so'raydi. `/auto` bilan so'ramasdan ishlashga o'tkazish mumkin.

## O'rnatish (bir marta, ~10 daqiqa)

**Kerak:** Python 3.10+ (python.org), ffmpeg.
- Windows: `winget install Python.Python.3.12` va `winget install ffmpeg`
- Mac: `brew install python ffmpeg`

**Kalitlar (.env fayliga yoziladi):**
1. **Telegram bot tokeni** — Telegram'da @BotFather → `/newbot` → nom bering → token keladi.
2. **OWNER_ID** — @userinfobot ga `/start` yozing → "Id" raqamini oling. Bot faqat shu ID ga bo'ysunadi.
3. **ANTHROPIC_API_KEY** — console.anthropic.com → API Keys. Bu Claude obunangizdan alohida, ishlatilgancha to'lanadi
   (oddiy topshiriq taxminan $0.02–0.30). Sarfni `/holat` ko'rsatadi; console'da oylik limit qo'yib qo'ying.
4. **ELEVENLABS_API_KEY** — elevenlabs.io → Developers → API Keys.
5. **ELEVENLABS_VOICE_ID** — Voices → "MEZON AI — Uzbek Male Professional" → ⋯ → Copy voice ID.

**Ishga tushirish:**
- Windows: `start.bat` ni ikki marta bosing. Birinchi marta hammasini o'rnatadi va `.env` ni ochadi — to'ldirib saqlang,
  keyin `start.bat` ni qayta bosing.
- Mac/Linux: terminalda `./start.sh`

Bot ishga tushganda Telegram'ga "🟢 Mezon Agent ishga tushdi" keladi. Notebuk yoniq va dastur ochiq turgan paytda ishlaydi.

## Buyruqlar
| | |
|---|---|
| `/new` | yangi suhbat (agent oldingi gaplarni unutadi) |
| `/stop` | joriy ishni to'xtatish |
| `/auto` | ruxsat so'ramasdan ishlash rejimi (yoq/o'chir) |
| `/papka D:\Projects` | agent ishlaydigan papkani almashtirish |
| `/holat` | papka, rejim, sarf |

## Misollar
- "Mezon uchun ruscha reklama video qil, chegirma 20% haqida"
- "Desktop'dagi barcha PDF larni bitta papkaga yig'"
- "donchi-enterprise loyihasida qarzlar sahifasi sekin ishlayapti, sababini top"
- 🎤 (ovozli) "Kechagi videoni o'zbekcha qilib qayta yubor"

## Papkalar
- `natijalar/` — tayyor videolar, ovozlar; `natijalar/kelgan_fayllar/` — siz yuborgan fayllar
- `reklama/` — video shabloni (`config_uz.json`, `config_ru.json` — yozuvlar va kontaktlar shu yerda)

## Muammolar
- **"Ruxsat kerak" ko'p chiqyapti** → `/auto` (ishonchli ishlar uchun).
- **ElevenLabs 401/402** → kalit noto'g'ri yoki kredit tugagan.
- **Video yig'ishda xato** → ffmpeg o'rnatilganini tekshiring (`ffmpeg -version`).
- Bot javob bermasa — notebukdagi qora oynada xato matnini ko'ring.

# Shazam & Music Downloader Telegram Bot

Instagram va YouTube havolalaridan video va musiqani yuklab beruvchi, hamda to'g'ridan-to'g'ri yuborilgan video/audio fayllardan musiqani **Shazam** orqali aniqlab **MP3** qilib beruvchi Telegram bot.

## Imkoniyatlari
- **3 ta til**: O'zbekcha (`uz`), Русский (`ru`) va English (`en`) — `/lang` buyrug'i yoki tugma orqali tilni almashtirish mumkin.
- **Instagram** (Reel, Post, Video) va **YouTube** (Video, Shorts, Music) havolalaridan **videoni ham** (50 MB gacha MP4), **musiqasini ham** Shazam orqali aniqlab to'liq **MP3** qilib yuklab beradi.
- Istasangiz, **«Videodagi asl audioni olish»** tugmasi orqali o'sha videodagi remix/cover ovozning o'zini ham MP3 qilib olishingiz mumkin.
- Shazam bazasidan topilmasa ham, videodagi asl audioni MP3 qilib ajratib beradi.
- Telegramga to'g'ridan-to'g'ri yuborilgan **video, yumaloq video, ovozli xabar va audio** fayllarni ham taniydi.
- Oddiy matn yozsangiz, YouTube'dan qo'shiq qidirib MP3 yuklab beradi.

---

## Lokal kompyuterda ishga tushirish

1. Telegram'da `@BotFather` ga kirib `/newbot` buyrug'i bilan yangi bot yarating va tokenni oling.
2. [.env.example](.env.example) faylidan `.env` nomli nusxa yarating va ichiga tokeningizni yozing:
   ```env
   BOT_TOKEN=1234567890:ABCdefGHIjklMNOpqrSTUvwxYZ
   ```
3. `run.bat` faylini ishga tushiring (yoki terminalda):
   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```

---

## GitHub'ga yuklash

Loyihada `.gitignore` sozlangan — `.env`, `.venv/`, `temp/`, `cookies.txt` va `*.db` fayllari GitHub'ga **yuklanmaydi** (tokeningiz xavfsiz qoladi).

Agar kompyuteringizda `git` o'rnatilgan bo'lsa:
```bash
git init
git add .
git commit -m "Initial commit: Shazam Music Bot"
git branch -M main
git remote add origin https://github.com/<USERNAME>/<REPO_NAME>.git
git push -u origin main
```
*(Agar `git` o'rnatilmagan bo'lsa, GitHub Desktop yoki GitHub saytidagi **Upload files** orqali yuklashingiz mumkin — faqat `.env`, `.venv`, `temp`, `user_settings.db` fayllarini yuklamang.)*

---

## Railway'ga joylashtirish (Deploy)

Loyiha Railway uchun tayyorlangan ([Dockerfile](Dockerfile), [railway.json](railway.json), [Procfile](Procfile), [.dockerignore](.dockerignore)):

1. [railway.app](https://railway.app) saytiga kiring va **New Project → Deploy from GitHub repo** ni tanlang.
2. O'zingizning GitHub repozitoriyangizni tanlang — Railway avtomatik ravishda `Dockerfile` orqali Python 3.12 + `ffmpeg` bilan build qiladi.
3. Loyihaning **Variables** bo'limiga kirib quyidagi o'zgaruvchini qo'shing:
   - `BOT_TOKEN` = `@BotFather` dan olingan token
4. Ixtiyoriy o'zgaruvchilar:
   - `MAX_DURATION_SECONDS` = `900` (maksimal video/audio davomiyligi, soniyada)
   - `COOKIES_CONTENT` = agar server IP da Instagram/YouTube cookie so'rasa, Netscape formatdagi `cookies.txt` matnini shu yerga qo'yishingiz mumkin
   - `DATA_DIR` = agar Railway Volume ulasangiz (masalan `/data`), foydalanuvchi tillari bazasi (`user_settings.db`) qayta deployda ham saqlanib qoladi
5. **Muhim:** Bot Railway'da ishga tushganda kompyuteringizdagi lokal botni (`main.py` / `run.bat`) to'xtating — aks holda bitta token bilan ikkita bot polling qilib `TelegramConflictError` beradi.

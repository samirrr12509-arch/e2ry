import sqlite3
from contextlib import closing
from pathlib import Path

SUPPORTED_LANGS = ("uz", "ru", "en")

LANG_LABELS = {
    "uz": "🇺🇿 O'zbekcha",
    "ru": "🇷🇺 Русский",
    "en": "🇬🇧 English",
}

TEXTS: dict[str, dict[str, str]] = {
    "uz": {
        "welcome": (
            "👋 <b>Assalomu alaykum! Shazam &amp; Music Botga xush kelibsiz!</b>\n\n"
            "Men sizga quyidagilarda yordam beraman:\n"
            "1️⃣ <b>Instagram</b> (Reel, Post, Video) yoki <b>YouTube</b> (Video, Shorts, Music) "
            "havolasini yuboring — <b>videosini ham</b>, ichidagi musiqasini ham Shazam orqali aniqlab <b>MP3</b> qilib yuklab beraman.\n"
            "2️⃣ <b>Video, yumaloq video, ovozli xabar yoki audio fayl</b> yuboring — "
            "musiqasini topib, to'liq MP3 ko'rinishida yuboraman.\n"
            "3️⃣ <b>Qo'shiq nomini yozing</b> — YouTube'dan qidirib MP3 yuklab beraman.\n\n"
            "👇 Shunchaki havola, video yoki qo'shiq nomini yuboring!"
        ),
        "help": (
            "ℹ️ <b>Foydalanish bo'yicha yo'riqnoma:</b>\n\n"
            "• <b>Havola yuborish:</b> YouTube yoki Instagram havolasini tashlang. "
            "Bot videoni (50 MB gacha) yuklaydi, ichidagi musiqani Shazam orqali topadi va to'liq MP3 yuboradi. "
            "Agar videodagi asl ovoz (remix/cover) kerak bo'lsa, ostidagi "
            "<i>«Videodagi asl audioni olish»</i> tugmasini bosing.\n"
            "• <b>Video / Audio yuborish:</b> Telegram orqali 20 MB gacha bo'lgan video, "
            "yumaloq video yoki ovozli xabar yuboring.\n"
            "• <b>Nomi bilan qidirish:</b> Masalan: <code>Konsta - Odamlar nima deydi</code>\n"
            "• <b>Tilni o'zgartirish:</b> /lang buyrug'ini yuboring."
        ),
        "choose_lang": "🌐 Tilni tanlang / Выберите язык / Choose language:",
        "lang_saved": "✅ Til saqlandi: <b>O'zbekcha</b>",
        "btn_change_lang": "🌐 Tilni o'zgartirish",
        "btn_original_audio": "🎧 Videodagi asl audioni olish",
        "btn_shazam": "🎵 Shazam",
        "btn_apple_music": "🍎 Apple Music",
        "status_downloading_link": "⏳ {platform} havolasi yuklanmoqda...",
        "status_downloading_media": "⏳ {label} yuklab olinmoqda...",
        "status_recognizing": "🎧 Shazam orqali musiqa aniqlanmoqda...",
        "status_found_downloading": "✅ Topildi: <b>{artist} — {title}</b>\n⬇️ To'liq MP3 yuklab olinmoqda...",
        "status_searching": "🔎 Qo'shiq qidirilmoqda...",
        "status_downloading_mp3": "⬇️ MP3 yuklab olinmoqda...",
        "status_extracting_original": "🎧 Videodagi asl audio MP3 ga o'girilmoqda...",
        "status_not_found_extracting": "🔍 Shazam bazasidan aniq trek topilmadi. Videodagi audio MP3 ga o'girilmoqda...",
        "video_too_large_note": "ℹ️ Video hajmi 50 MB dan katta bo'lgani uchun faqat musiqasi yuborilmoqda.",
        "track_artist": "👤 <b>Ijrochi:</b> {artist}",
        "track_album": "💿 <b>Albom:</b> {album}",
        "track_genre": "🎼 <b>Janr:</b> {genre}",
        "track_year": "📅 <b>Yil:</b> {year}",
        "unknown_artist": "Noma'lum ijrochi",
        "fallback_caption_after_track": "ℹ️ To'liq trek topilmadi, videodagi asl audio yuborildi.",
        "fallback_caption_no_match": "🎵 Shazamda aniq moslik topilmadi, lekin videodagi asl audio yuklab berildi.",
        "track_found_mp3_failed": "⚠️ Trek aniqlandi, lekin to'liq MP3 yuklab olishda xatolik yuz berdi.",
        "voice_not_recognized": (
            "😔 Afsuski, ushbu audiodagi musiqani Shazam orqali aniqlab bo'lmadi.\n"
            "Iltimos, tiniqroq va kamida 5–10 soniyalik musiqa parchasini yuboring."
        ),
        "unsupported_url": (
            "⚠️ Hozircha faqat <b>YouTube</b> va <b>Instagram</b> havolalari qo'llab-quvvatlanadi.\n\n"
            "Yoki video / audio fayl yuboring, yoxud qo'shiq nomini yozing."
        ),
        "query_length_hint": "🔎 Qidirish uchun qo'shiq nomini qisqaroq va aniqroq yozing.",
        "search_empty": "😔 Afsuski, bu so'rov bo'yicha qo'shiq topilmadi.",
        "search_results_title": "🎶 <b>«{query}»</b> bo'yicha topilgan natijalar:\nYuklab olish uchun keraklisini tanlang:",
        "send_video_or_audio": "⚠️ Iltimos, video yoki audio formatdagi fayl yuboring.",
        "tg_file_too_big_download": (
            "❌ Fayl hajmi 20 MB dan katta (Telegram Bot limiti).\n"
            "Iltimos, kichikroq parcha kesib yuboring yoki YouTube/Instagram havolasini tashlang."
        ),
        "tg_download_failed": "❌ Faylni Telegramdan yuklab bo'lmadi (hajmi juda katta bo'lishi mumkin).",
        "unexpected_link_error": "❌ Havolani qayta ishlashda kutilmagan xatolik yuz berdi.",
        "unexpected_media_error": "❌ Faylni qayta ishlashda xatolik yuz berdi.",
        "unexpected_download_error": "❌ Musiqani yuklab olishda xatolik yuz berdi.",
        "unexpected_original_error": "❌ Asl audioni yuklashda xatolik yuz berdi.",
        "cb_invalid_choice": "Noto'g'ri tanlov.",
        "cb_downloading": "Yuklab olinmoqda...",
        "cb_preparing_original": "Videodagi asl audio tayyorlanmoqda...",
        "cb_expired": "Bu tugma muddati tugagan. Iltimos, havola yoki videoni qayta yuboring.",
        "cb_first_page": "Bu birinchi sahifa.",
        "cb_last_page": "Bu oxirgi sahifa.",
        "cb_search_expired": "Qidiruv muddati tugagan. Qo'shiq nomini qayta yozing.",
        "label_video": "video",
        "label_video_note": "yumaloq video",
        "label_voice": "ovozli xabar",
        "label_audio": "audio",
        "label_video_file": "video fayl",
        "label_audio_file": "audio fayl",
        "default_video_audio_title": "Videodagi audio",
        "err_ig_private": "Bu Instagram posti yopiq yoki cookie talab qilmoqda. Ommaviy Reel/post havolasini yuboring.",
        "err_private": "Bu video yopiq yoki avtorizatsiya talab qiladi.",
        "err_unavailable": "Video topilmadi yoki o'chirib yuborilgan.",
        "err_too_long": "Media juda uzun ({duration}). Maksimal ruxsat etilgan vaqt: {max_duration}.",
        "err_duration_generic": "Video davomiyligi juda uzun.",
        "err_download_failed": "Havoladan media yuklab bo'lmadi. Boshqa havola sinab ko'ring.",
        "err_no_info": "Havola bo'yicha ma'lumot olinmadi.",
        "err_file_missing": "Yuklangan fayl topilmadi.",
        "err_not_found": "Musiqa topilmadi.",
        "err_search_not_found": "Qidiruv bo'yicha musiqa topilmadi.",
        "err_no_url": "Musiqa havolasini olib bo'lmadi.",
        "err_ffmpeg_sample": "Media fayldan audio ajratib bo'lmadi.",
        "err_ffmpeg_mp3": "Faylni MP3 formatiga o'girishda xatolik yuz berdi.",
        "err_tg_file_too_big_upload": "Audio fayl hajmi Telegram limiti (50 MB) dan oshib ketdi.",
        "err_tg_file_path": "Telegramdan fayl yo'lini olib bo'lmadi.",
        "cmd_start_desc": "Botni ishga tushirish",
        "cmd_help_desc": "Yordam va qo'llanma",
        "cmd_lang_desc": "Tilni o'zgartirish (UZ / RU / EN)",
    },
    "ru": {
        "welcome": (
            "👋 <b>Здравствуйте! Добро пожаловать в Shazam &amp; Music Bot!</b>\n\n"
            "Вот чем я могу помочь:\n"
            "1️⃣ Отправьте ссылку из <b>Instagram</b> (Reel, Post, Video) или <b>YouTube</b> (Video, Shorts, Music) "
            "— я скачаю <b>само видео</b>, распознаю музыку через Shazam и пришлю её в <b>MP3</b>.\n"
            "2️⃣ Отправьте <b>видео, кружочек, голосовое сообщение или аудиофайл</b> — "
            "я найду трек и пришлю полный MP3.\n"
            "3️⃣ Напишите <b>название песни</b> — я найду её на YouTube и скачаю в MP3.\n\n"
            "👇 Просто отправьте ссылку, видео или название песни!"
        ),
        "help": (
            "ℹ️ <b>Инструкция по использованию:</b>\n\n"
            "• <b>Отправка ссылки:</b> Пришлите ссылку на YouTube или Instagram. "
            "Бот скачает видео (до 50 МБ), распознает музыку через Shazam и отправит полный MP3. "
            "Если нужен оригинальный звук из видео (remix/cover), нажмите кнопку "
            "<i>«Скачать оригинальное аудио»</i>.\n"
            "• <b>Видео / Аудио:</b> Отправьте видео, кружочек или голосовое до 20 МБ.\n"
            "• <b>Поиск по названию:</b> Например: <code>Miyagi - Minor</code>\n"
            "• <b>Смена языка:</b> Отправьте команду /lang."
        ),
        "choose_lang": "🌐 Выберите язык / Tilni tanlang / Choose language:",
        "lang_saved": "✅ Язык сохранён: <b>Русский</b>",
        "btn_change_lang": "🌐 Сменить язык",
        "btn_original_audio": "🎧 Скачать оригинальное аудио",
        "btn_shazam": "🎵 Shazam",
        "btn_apple_music": "🍎 Apple Music",
        "status_downloading_link": "⏳ Загружаю ссылку {platform}...",
        "status_downloading_media": "⏳ Загружаю {label}...",
        "status_recognizing": "🎧 Распознаю музыку через Shazam...",
        "status_found_downloading": "✅ Найдено: <b>{artist} — {title}</b>\n⬇️ Скачиваю полный MP3...",
        "status_searching": "🔎 Ищу песню...",
        "status_downloading_mp3": "⬇️ Скачиваю MP3...",
        "status_extracting_original": "🎧 Извлекаю оригинальное аудио в MP3...",
        "status_not_found_extracting": "🔍 Трек не найден в базе Shazam. Конвертирую аудио из видео в MP3...",
        "video_too_large_note": "ℹ️ Видео превышает лимит Telegram (50 МБ), поэтому отправляю только музыку.",
        "track_artist": "👤 <b>Исполнитель:</b> {artist}",
        "track_album": "💿 <b>Альбом:</b> {album}",
        "track_genre": "🎼 <b>Жанр:</b> {genre}",
        "track_year": "📅 <b>Год:</b> {year}",
        "unknown_artist": "Неизвестный исполнитель",
        "fallback_caption_after_track": "ℹ️ Полный трек не найден, отправлено оригинальное аудио из видео.",
        "fallback_caption_no_match": "🎵 Точное совпадение в Shazam не найдено, но оригинальное аудио из видео извлечено.",
        "track_found_mp3_failed": "⚠️ Трек распознан, но не удалось скачать полный MP3.",
        "voice_not_recognized": (
            "😔 К сожалению, не удалось распознать музыку через Shazam.\n"
            "Пожалуйста, отправьте более чёткий фрагмент длиной не менее 5–10 секунд."
        ),
        "unsupported_url": (
            "⚠️ Пока поддерживаются только ссылки <b>YouTube</b> и <b>Instagram</b>.\n\n"
            "Либо отправьте видео / аудиофайл, или напишите название песни."
        ),
        "query_length_hint": "🔎 Для поиска напишите название песни короче и точнее.",
        "search_empty": "😔 К сожалению, по этому запросу ничего не найдено.",
        "search_results_title": "🎶 Результаты по запросу <b>«{query}»</b>:\nВыберите нужный вариант:",
        "send_video_or_audio": "⚠️ Пожалуйста, отправьте файл в формате видео или аудио.",
        "tg_file_too_big_download": (
            "❌ Размер файла больше 20 МБ (лимит Telegram Bot API).\n"
            "Пожалуйста, обрежьте файл или отправьте ссылку на YouTube/Instagram."
        ),
        "tg_download_failed": "❌ Не удалось скачать файл из Telegram (возможно, он слишком большой).",
        "unexpected_link_error": "❌ Произошла непредвиденная ошибка при обработке ссылки.",
        "unexpected_media_error": "❌ Произошла ошибка при обработке файла.",
        "unexpected_download_error": "❌ Ошибка при скачивании музыки.",
        "unexpected_original_error": "❌ Ошибка при извлечении оригинального аудио.",
        "cb_invalid_choice": "Неверный выбор.",
        "cb_downloading": "Скачиваю...",
        "cb_preparing_original": "Готовлю оригинальное аудио...",
        "cb_expired": "Срок действия кнопки истёк. Отправьте ссылку или видео повторно.",
        "cb_first_page": "Это первая страница.",
        "cb_last_page": "Это последняя страница.",
        "cb_search_expired": "Поиск устарел. Отправьте название песни снова.",
        "label_video": "видео",
        "label_video_note": "видеосообщение",
        "label_voice": "голосовое сообщение",
        "label_audio": "аудио",
        "label_video_file": "видеофайл",
        "label_audio_file": "аудиофайл",
        "default_video_audio_title": "Аудио из видео",
        "err_ig_private": "Этот пост Instagram закрыт или требует cookies. Отправьте публичный Reel или пост.",
        "err_private": "Это видео закрыто или требует авторизации.",
        "err_unavailable": "Видео не найдено или было удалено.",
        "err_too_long": "Медиа слишком длинное ({duration}). Максимальная длительность: {max_duration}.",
        "err_duration_generic": "Длительность видео слишком большая.",
        "err_download_failed": "Не удалось скачать медиа по ссылке. Попробуйте другую ссылку.",
        "err_no_info": "Не удалось получить информацию по ссылке.",
        "err_file_missing": "Скачанный файл не найден.",
        "err_not_found": "Музыка не найдена.",
        "err_search_not_found": "По вашему запросу музыка не найдена.",
        "err_no_url": "Не удалось получить ссылку на музыку.",
        "err_ffmpeg_sample": "Не удалось извлечь аудио из медиафайла.",
        "err_ffmpeg_mp3": "Ошибка при конвертации файла в MP3.",
        "err_tg_file_too_big_upload": "Размер MP3 превышает лимит Telegram (50 МБ).",
        "err_tg_file_path": "Не удалось получить путь к файлу из Telegram.",
        "cmd_start_desc": "Запустить бота",
        "cmd_help_desc": "Инструкция и помощь",
        "cmd_lang_desc": "Сменить язык (UZ / RU / EN)",
    },
    "en": {
        "welcome": (
            "👋 <b>Hello! Welcome to Shazam &amp; Music Bot!</b>\n\n"
            "Here is what I can do for you:\n"
            "1️⃣ Send an <b>Instagram</b> (Reel, Post, Video) or <b>YouTube</b> (Video, Shorts, Music) link "
            "— I'll download <b>the video</b>, recognize the music with Shazam, and send the <b>MP3</b>.\n"
            "2️⃣ Send a <b>video, video note, voice message, or audio file</b> — "
            "I'll identify the song and send the full MP3.\n"
            "3️⃣ Type a <b>song name</b> — I'll search YouTube and download the MP3.\n\n"
            "👇 Just send a link, video, or song name!"
        ),
        "help": (
            "ℹ️ <b>How to use the bot:</b>\n\n"
            "• <b>Send a link:</b> Paste a YouTube or Instagram link. "
            "The bot downloads the video (up to 50 MB), identifies the track via Shazam, and sends the full MP3. "
            "If you want the original audio from the video (remix/cover), tap "
            "<i>\"Get original video audio\"</i>.\n"
            "• <b>Send Video / Audio:</b> Send a video, video note, or voice message up to 20 MB.\n"
            "• <b>Search by name:</b> For example: <code>The Weeknd - Blinding Lights</code>\n"
            "• <b>Change language:</b> Send /lang."
        ),
        "choose_lang": "🌐 Choose language / Tilni tanlang / Выберите язык:",
        "lang_saved": "✅ Language saved: <b>English</b>",
        "btn_change_lang": "🌐 Change language",
        "btn_original_audio": "🎧 Get original video audio",
        "btn_shazam": "🎵 Shazam",
        "btn_apple_music": "🍎 Apple Music",
        "status_downloading_link": "⏳ Downloading {platform} link...",
        "status_downloading_media": "⏳ Downloading {label}...",
        "status_recognizing": "🎧 Identifying music with Shazam...",
        "status_found_downloading": "✅ Found: <b>{artist} — {title}</b>\n⬇️ Downloading full MP3...",
        "status_searching": "🔎 Searching for song...",
        "status_downloading_mp3": "⬇️ Downloading MP3...",
        "status_extracting_original": "🎧 Converting original video audio to MP3...",
        "status_not_found_extracting": "🔍 No exact match in Shazam. Extracting video audio as MP3...",
        "video_too_large_note": "ℹ️ Video exceeds Telegram's 50 MB limit, sending the music only.",
        "track_artist": "👤 <b>Artist:</b> {artist}",
        "track_album": "💿 <b>Album:</b> {album}",
        "track_genre": "🎼 <b>Genre:</b> {genre}",
        "track_year": "📅 <b>Year:</b> {year}",
        "unknown_artist": "Unknown artist",
        "fallback_caption_after_track": "ℹ️ Full track wasn't found, sent the original audio from the video.",
        "fallback_caption_no_match": "🎵 No exact match on Shazam, but the video's original audio was extracted.",
        "track_found_mp3_failed": "⚠️ Track recognized, but failed to download the full MP3.",
        "voice_not_recognized": (
            "😔 Sorry, I couldn't recognize the music via Shazam.\n"
            "Please send a clearer clip of at least 5–10 seconds."
        ),
        "unsupported_url": (
            "⚠️ Currently only <b>YouTube</b> and <b>Instagram</b> links are supported.\n\n"
            "Alternatively, send a video / audio file, or type a song name."
        ),
        "query_length_hint": "🔎 Please enter a shorter, clearer song name to search.",
        "search_empty": "😔 Sorry, no tracks were found for this query.",
        "search_results_title": "🎶 Search results for <b>\"{query}\"</b>:\nChoose a track to download:",
        "send_video_or_audio": "⚠️ Please send a video or audio file.",
        "tg_file_too_big_download": (
            "❌ File size exceeds 20 MB (Telegram Bot API limit).\n"
            "Please send a shorter clip or share a YouTube/Instagram link."
        ),
        "tg_download_failed": "❌ Failed to download the file from Telegram (it may be too large).",
        "unexpected_link_error": "❌ An unexpected error occurred while processing the link.",
        "unexpected_media_error": "❌ An error occurred while processing the file.",
        "unexpected_download_error": "❌ Failed to download the track.",
        "unexpected_original_error": "❌ Failed to extract the original audio.",
        "cb_invalid_choice": "Invalid selection.",
        "cb_downloading": "Downloading...",
        "cb_preparing_original": "Preparing original audio...",
        "cb_expired": "This button has expired. Please resend the link or video.",
        "cb_first_page": "Already on the first page.",
        "cb_last_page": "Already on the last page.",
        "cb_search_expired": "This search has expired. Please send the song name again.",
        "label_video": "video",
        "label_video_note": "video note",
        "label_voice": "voice message",
        "label_audio": "audio",
        "label_video_file": "video file",
        "label_audio_file": "audio file",
        "default_video_audio_title": "Video audio",
        "err_ig_private": "This Instagram post is private or requires cookies. Please send a public Reel or post.",
        "err_private": "This video is private or requires authentication.",
        "err_unavailable": "Video not found or has been removed.",
        "err_too_long": "Media is too long ({duration}). Maximum allowed duration: {max_duration}.",
        "err_duration_generic": "Video duration is too long.",
        "err_download_failed": "Could not download media from this link. Please try another link.",
        "err_no_info": "Could not retrieve media information from the link.",
        "err_file_missing": "Downloaded file was not found.",
        "err_not_found": "Track not found.",
        "err_search_not_found": "No tracks found for this query.",
        "err_no_url": "Could not resolve the track URL.",
        "err_ffmpeg_sample": "Failed to extract an audio clip from the media file.",
        "err_ffmpeg_mp3": "Failed to convert the file to MP3 format.",
        "err_tg_file_too_big_upload": "Audio file exceeds Telegram's 50 MB upload limit.",
        "err_tg_file_path": "Could not retrieve file path from Telegram.",
        "cmd_start_desc": "Start the bot",
        "cmd_help_desc": "Help and guide",
        "cmd_lang_desc": "Change language (UZ / RU / EN)",
    },
}


class LanguageStore:
    """Foydalanuvchi tillarini SQLite bazasida saqlaydi."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._cache: dict[int, str] = {}
        self._init_db()

    def _init_db(self) -> None:
        with closing(sqlite3.connect(self._db_path)) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_languages (
                    user_id INTEGER PRIMARY KEY,
                    lang TEXT NOT NULL
                )
                """
            )

    def get(self, user_id: int | None, telegram_lang_code: str | None = None) -> str:
        if user_id is not None and user_id in self._cache:
            return self._cache[user_id]

        if user_id is not None:
            with closing(sqlite3.connect(self._db_path)) as conn:
                row = conn.execute(
                    "SELECT lang FROM user_languages WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
            if row and row[0] in SUPPORTED_LANGS:
                self._cache[user_id] = row[0]
                return row[0]

        code = (telegram_lang_code or "").lower().split("-")[0]
        if code in SUPPORTED_LANGS:
            return code
        return "uz"

    def set(self, user_id: int, lang: str) -> str:
        normalized = lang if lang in SUPPORTED_LANGS else "uz"
        self._cache[user_id] = normalized
        with closing(sqlite3.connect(self._db_path)) as conn, conn:
            conn.execute(
                """
                INSERT INTO user_languages (user_id, lang)
                VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET lang = excluded.lang
                """,
                (user_id, normalized),
            )
        return normalized


def tr(lang: str, key: str, **kwargs: object) -> str:
    """Berilgan til bo'yicha matnni qaytaradi (topilmasa key'ning o'zi)."""
    table = TEXTS.get(lang, TEXTS["uz"])
    template = table.get(key) or TEXTS["uz"].get(key) or key
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template

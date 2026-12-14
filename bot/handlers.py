import asyncio
import html
import logging
import secrets
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardMarkup, Message, User

from bot.i18n import SUPPORTED_LANGS, LanguageStore, tr
from bot.keyboards import (
    build_language_keyboard,
    build_paginated_search_keyboard,
    build_start_keyboard,
    build_track_keyboard,
)
from config import Settings
from services.media import (
    DownloadedAudio,
    DownloadedSource,
    MediaError,
    SearchResult,
    cleanup_dir,
    convert_to_mp3,
    create_work_dir,
    download_mp3_by_query,
    download_mp3_from_url,
    download_source_media,
    extract_first_url,
    extract_supported_url,
    format_short_duration,
    sanitize_filename,
    search_youtube_tracks,
)
from services.shazam_service import ShazamService, TrackInfo

logger = logging.getLogger(__name__)
router = Router()

MEDIA_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v",
    ".mp3", ".m4a", ".ogg", ".oga", ".wav", ".flac", ".aac", ".opus",
}


@dataclass(frozen=True)
class CachedSource:
    kind: str  # "url" | "tg_file"
    value: str
    title: str | None = None
    performer: str | None = None


class SourceCache:
    """Asl video/havola manbalarini callback tugmalar uchun xotirada cheklangan holda saqlaydi."""

    def __init__(self, max_size: int = 500) -> None:
        self._items: OrderedDict[str, CachedSource] = OrderedDict()
        self._max_size = max_size

    def put(self, item: CachedSource) -> str:
        token = secrets.token_urlsafe(6)
        self._items[token] = item
        self._items.move_to_end(token)
        while len(self._items) > self._max_size:
            self._items.popitem(last=False)
        return token

    def get(self, token: str) -> CachedSource | None:
        return self._items.get(token)


source_cache = SourceCache()

SEARCH_PAGE_SIZE = 10


@dataclass(frozen=True)
class SearchSession:
    query: str
    results: tuple[SearchResult, ...]


class SearchCache:
    """Qidiruv natijalarini sahifalash tugmalari uchun xotirada saqlaydi."""

    def __init__(self, max_size: int = 500) -> None:
        self._items: OrderedDict[str, SearchSession] = OrderedDict()
        self._max_size = max_size

    def put(self, query: str, results: list[SearchResult]) -> str:
        token = secrets.token_urlsafe(6)
        self._items[token] = SearchSession(query=query, results=tuple(results))
        self._items.move_to_end(token)
        while len(self._items) > self._max_size:
            self._items.popitem(last=False)
        return token

    def get(self, token: str) -> SearchSession | None:
        return self._items.get(token)


search_cache = SearchCache()


def _render_search_page(
    session: SearchSession,
    token: str,
    page: int,
) -> tuple[str, InlineKeyboardMarkup]:
    total = len(session.results)
    total_pages = max(1, (total + SEARCH_PAGE_SIZE - 1) // SEARCH_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start = page * SEARCH_PAGE_SIZE
    page_items = list(session.results[start : start + SEARCH_PAGE_SIZE])

    header = f"🔍 {html.escape(session.query)}"
    if total_pages > 1 and page > 0:
        header += f" ({page + 1}/{total_pages})"

    lines: list[str] = []
    for offset, item in enumerate(page_items, start=start + 1):
        title = item.title.strip()
        if len(title) > 95:
            title = title[:94].rstrip() + "…"
        dur = format_short_duration(item.duration)
        lines.append(f"<b>{offset}.</b> {html.escape(title)} <b>{dur}</b>")

    text = f"{header}\n\n" + "\n".join(lines)
    keyboard = build_paginated_search_keyboard(
        page_items=page_items,
        token=token,
        page=page,
        total_pages=total_pages,
        start_index=start + 1,
    )
    return text, keyboard


def _resolve_lang(lang_store: LanguageStore, user: User | None) -> str:
    if user is None:
        return "uz"
    return lang_store.get(user.id, user.language_code)


def _format_media_error(lang: str, exc: MediaError) -> str:
    return tr(lang, exc.key, **exc.params)


async def _safe_edit(msg: Message, text: str) -> None:
    try:
        await msg.edit_text(text)
    except TelegramBadRequest:
        pass


async def _safe_delete(msg: Message) -> None:
    try:
        await msg.delete()
    except TelegramBadRequest:
        pass


def _format_track_caption(track: TrackInfo, lang: str = "uz") -> str:
    artist = track.artist or tr(lang, "unknown_artist")
    lines = [
        f"🎵 <b>{html.escape(track.title)}</b>",
        tr(lang, "track_artist", artist=html.escape(artist)),
    ]
    if track.album:
        lines.append(tr(lang, "track_album", album=html.escape(track.album)))
    if track.genre:
        lines.append(tr(lang, "track_genre", genre=html.escape(track.genre)))
    if track.release_year:
        lines.append(tr(lang, "track_year", year=html.escape(track.release_year)))
    return "\n".join(lines)


async def _send_track_card(
    message: Message,
    track: TrackInfo,
    lang: str,
    original_token: str | None = None,
) -> None:
    caption = _format_track_caption(track, lang=lang)
    keyboard = build_track_keyboard(track, lang=lang, original_token=original_token)
    if track.cover_url:
        try:
            await message.answer_photo(
                photo=track.cover_url,
                caption=caption,
                reply_markup=keyboard,
            )
            return
        except TelegramBadRequest:
            pass
    await message.answer(caption, reply_markup=keyboard, disable_web_page_preview=True)


async def _send_audio_file(
    message: Message,
    audio: DownloadedAudio,
    max_upload_bytes: int,
    caption: str | None = None,
) -> None:
    size = audio.file_path.stat().st_size
    if size > max_upload_bytes:
        raise MediaError("err_tg_file_too_big_upload")
    thumb = (
        FSInputFile(audio.thumbnail_path)
        if audio.thumbnail_path and audio.thumbnail_path.exists()
        else None
    )
    clean_title = (audio.title or "Audio").strip()[:120]
    clean_performer = audio.performer.strip()[:120] if audio.performer else None
    file_base = f"{clean_performer} - {clean_title}" if clean_performer else clean_title
    send_filename = f"{sanitize_filename(file_base)}.mp3"
    audio_input = FSInputFile(audio.file_path, filename=send_filename)
    try:
        await message.answer_audio(
            audio=audio_input,
            title=clean_title,
            performer=clean_performer,
            duration=audio.duration,
            thumbnail=thumb,
            caption=caption,
        )
    except TelegramBadRequest:
        if thumb is None:
            raise
        # Agar Telegram muqova rasmini qabul qilmasa, audioning o'zini muqovasiz yuboramiz
        await message.answer_audio(
            audio=FSInputFile(audio.file_path, filename=send_filename),
            title=clean_title,
            performer=clean_performer,
            duration=audio.duration,
            caption=caption,
        )


async def _send_source_video(
    message: Message,
    source: DownloadedSource,
    settings: Settings,
    lang: str,
) -> None:
    """Havoladan yuklangan videoni Telegramga yuboradi (hajm limitdan oshsa xabar beradi)."""
    if not source.has_video:
        await message.answer(tr(lang, "video_too_large_note"))
        return

    size = source.file_path.stat().st_size
    if size > settings.max_telegram_upload_bytes:
        await message.answer(tr(lang, "video_too_large_note"))
        return

    try:
        await message.answer_video(
            video=FSInputFile(source.file_path),
            caption=f"🎬 <b>{html.escape(source.title[:200])}</b>",
            duration=source.duration,
            supports_streaming=True,
        )
    except TelegramBadRequest as exc:
        logger.warning("Failed to send source video: %s", exc)


async def _deliver_track_or_fallback(
    message: Message,
    status_msg: Message,
    media_path: Path,
    work_dir: Path,
    settings: Settings,
    lang: str,
    track: TrackInfo | None,
    fallback_title: str,
    fallback_performer: str | None,
    allow_fallback_audio: bool,
    original_source: CachedSource | None,
) -> None:
    """Shazam natijasiga ko'ra to'liq MP3 yoki videodan ajratilgan MP3 yuboradi."""
    if track:
        artist_display = track.artist or tr(lang, "unknown_artist")
        await _safe_edit(
            status_msg,
            tr(
                lang,
                "status_found_downloading",
                artist=html.escape(artist_display),
                title=html.escape(track.title),
            ),
        )
        original_token = source_cache.put(original_source) if original_source else None
        try:
            audio = await download_mp3_by_query(
                query=track.search_query,
                work_dir=work_dir,
                title=track.title,
                performer=artist_display,
                cover_url=track.cover_url,
                cookies_file=settings.cookies_file,
                max_duration=settings.max_duration_seconds,
            )
            await _send_track_card(message, track, lang=lang, original_token=original_token)
            await _send_audio_file(message, audio, settings.max_telegram_upload_bytes)
            await _safe_delete(status_msg)
            return
        except MediaError as exc:
            logger.warning("Full track download failed for %s: %s", track.search_query, exc)
            if not allow_fallback_audio:
                await _send_track_card(message, track, lang=lang, original_token=None)
                await _safe_edit(status_msg, tr(lang, "track_found_mp3_failed"))
                return

            mp3_path = await convert_to_mp3(
                media_path,
                work_dir / "fallback.mp3",
                title=track.title,
                performer=artist_display,
            )
            fallback_audio = DownloadedAudio(
                file_path=mp3_path,
                title=track.title,
                performer=artist_display,
                duration=None,
                thumbnail_path=None,
            )
            await _send_track_card(message, track, lang=lang, original_token=None)
            await _send_audio_file(
                message,
                fallback_audio,
                settings.max_telegram_upload_bytes,
                caption=tr(lang, "fallback_caption_after_track"),
            )
            await _safe_delete(status_msg)
            return

    if not allow_fallback_audio:
        await _safe_edit(status_msg, tr(lang, "voice_not_recognized"))
        return

    await _safe_edit(status_msg, tr(lang, "status_not_found_extracting"))
    mp3_path = await convert_to_mp3(
        media_path,
        work_dir / "extracted.mp3",
        title=fallback_title,
        performer=fallback_performer,
    )
    extracted = DownloadedAudio(
        file_path=mp3_path,
        title=fallback_title,
        performer=fallback_performer,
        duration=None,
        thumbnail_path=None,
    )
    await _send_audio_file(
        message,
        extracted,
        settings.max_telegram_upload_bytes,
        caption=tr(lang, "fallback_caption_no_match"),
    )
    await _safe_delete(status_msg)


@router.message(CommandStart())
async def cmd_start(message: Message, lang_store: LanguageStore) -> None:
    lang = _resolve_lang(lang_store, message.from_user)
    await message.answer(
        tr(lang, "welcome"),
        reply_markup=build_start_keyboard(lang),
    )


@router.message(Command("help"))
async def cmd_help(message: Message, lang_store: LanguageStore) -> None:
    lang = _resolve_lang(lang_store, message.from_user)
    await message.answer(
        tr(lang, "help"),
        reply_markup=build_start_keyboard(lang),
    )


@router.message(Command("lang", "language"))
async def cmd_lang(message: Message, lang_store: LanguageStore) -> None:
    lang = _resolve_lang(lang_store, message.from_user)
    await message.answer(
        tr(lang, "choose_lang"),
        reply_markup=build_language_keyboard(),
    )


@router.callback_query(F.data == "open_lang")
async def callback_open_lang(callback: CallbackQuery, lang_store: LanguageStore) -> None:
    if not callback.message:
        return
    lang = _resolve_lang(lang_store, callback.from_user)
    await callback.answer()
    await callback.message.answer(
        tr(lang, "choose_lang"),
        reply_markup=build_language_keyboard(),
    )


@router.callback_query(F.data.startswith("lang:"))
async def callback_set_lang(callback: CallbackQuery, lang_store: LanguageStore) -> None:
    if not callback.message or not callback.data:
        return
    chosen = callback.data.split(":", 1)[1].strip()
    if chosen not in SUPPORTED_LANGS:
        return
    lang = lang_store.set(callback.from_user.id, chosen)
    await callback.answer()
    try:
        await callback.message.edit_text(tr(lang, "lang_saved"))
    except TelegramBadRequest:
        await callback.message.answer(tr(lang, "lang_saved"))
    await callback.message.answer(
        tr(lang, "welcome"),
        reply_markup=build_start_keyboard(lang),
    )


@router.message(F.text)
async def handle_text(
    message: Message,
    settings: Settings,
    lang_store: LanguageStore,
    shazam_service: ShazamService,
) -> None:
    lang = _resolve_lang(lang_store, message.from_user)
    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        return

    supported = extract_supported_url(text)
    if supported:
        platform, url = supported
        platform_name = "Instagram" if platform == "instagram" else "YouTube"
        status_msg = await message.answer(
            tr(lang, "status_downloading_link", platform=platform_name)
        )
        work_dir = create_work_dir(settings.temp_dir, prefix=f"{platform}_")
        try:
            source = await download_source_media(
                url=url,
                platform=platform,
                work_dir=work_dir,
                cookies_file=settings.cookies_file,
                max_duration=settings.max_duration_seconds,
            )
            await _safe_edit(status_msg, tr(lang, "status_recognizing"))

            # Videoni yuborish va Shazam orqali musiqani aniqlashni parallel bajaramiz
            _, track = await asyncio.gather(
                _send_source_video(message, source, settings, lang),
                shazam_service.recognize(source.file_path, work_dir),
            )

            await _deliver_track_or_fallback(
                message=message,
                status_msg=status_msg,
                media_path=source.file_path,
                work_dir=work_dir,
                settings=settings,
                lang=lang,
                track=track,
                fallback_title=source.title,
                fallback_performer=source.uploader,
                allow_fallback_audio=True,
                original_source=CachedSource(
                    kind="url",
                    value=url,
                    title=source.title,
                    performer=source.uploader,
                ),
            )
        except MediaError as exc:
            await _safe_edit(status_msg, f"❌ {html.escape(_format_media_error(lang, exc))}")
        except Exception:
            logger.exception("Unexpected error processing URL: %s", url)
            await _safe_edit(status_msg, tr(lang, "unexpected_link_error"))
        finally:
            cleanup_dir(work_dir)
        return

    other_url = extract_first_url(text)
    if other_url:
        await message.answer(tr(lang, "unsupported_url"))
        return

    if len(text) < 2 or len(text) > 120:
        await message.answer(tr(lang, "query_length_hint"))
        return

    status_msg = await message.answer(tr(lang, "status_searching"))
    raw_results = await search_youtube_tracks(
        text,
        limit=30,
        cookies_file=settings.cookies_file,
    )
    results = [
        r for r in raw_results
        if r.duration is None or 0 < r.duration <= settings.max_duration_seconds
    ] or raw_results
    if not results:
        await _safe_edit(status_msg, tr(lang, "search_empty"))
        return

    token = search_cache.put(text, results)
    page_text, keyboard = _render_search_page(
        SearchSession(query=text, results=tuple(results)),
        token=token,
        page=0,
    )
    await status_msg.edit_text(
        page_text,
        reply_markup=keyboard,
        disable_web_page_preview=True,
    )


def _extract_telegram_media(message: Message) -> tuple[str, str, bool, str] | None:
    """Xabardan (file_id, ext, is_video_like, label_key) ajratib oladi."""
    if message.video:
        return message.video.file_id, ".mp4", True, "label_video"
    if message.video_note:
        return message.video_note.file_id, ".mp4", True, "label_video_note"
    if message.voice:
        return message.voice.file_id, ".ogg", False, "label_voice"
    if message.audio:
        ext = Path(message.audio.file_name or "audio.mp3").suffix or ".mp3"
        return message.audio.file_id, ext, False, "label_audio"
    if message.document:
        mime = (message.document.mime_type or "").lower()
        name = message.document.file_name or ""
        ext = Path(name).suffix.lower()
        if mime.startswith("video/") or ext in {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}:
            return message.document.file_id, ext or ".mp4", True, "label_video_file"
        if mime.startswith("audio/") or ext in MEDIA_EXTENSIONS:
            return message.document.file_id, ext or ".mp3", False, "label_audio_file"
    return None


def _get_telegram_file_size(message: Message) -> int | None:
    for media in (
        message.video,
        message.video_note,
        message.voice,
        message.audio,
        message.document,
    ):
        if media is not None:
            return media.file_size
    return None


@router.message(F.video | F.video_note | F.voice | F.audio | F.document)
async def handle_media(
    message: Message,
    bot: Bot,
    settings: Settings,
    lang_store: LanguageStore,
    shazam_service: ShazamService,
) -> None:
    lang = _resolve_lang(lang_store, message.from_user)
    extracted = _extract_telegram_media(message)
    if not extracted:
        await message.answer(tr(lang, "send_video_or_audio"))
        return

    file_id, ext, is_video_like, label_key = extracted
    file_size = _get_telegram_file_size(message)
    if file_size and file_size > settings.max_telegram_download_bytes:
        await message.answer(tr(lang, "tg_file_too_big_download"))
        return

    label = tr(lang, label_key)
    status_msg = await message.answer(tr(lang, "status_downloading_media", label=label))
    work_dir = create_work_dir(settings.temp_dir, prefix="tg_")
    try:
        tg_file = await bot.get_file(file_id)
        if not tg_file.file_path:
            raise MediaError("err_tg_file_path")
        local_path = work_dir / f"input{ext}"
        await bot.download_file(tg_file.file_path, destination=local_path)

        fallback_title = tr(lang, "default_video_audio_title")
        fallback_performer = None
        if message.audio:
            fallback_title = message.audio.title or message.audio.file_name or fallback_title
            fallback_performer = message.audio.performer

        cached = (
            CachedSource(
                kind="tg_file",
                value=file_id,
                title=fallback_title,
                performer=fallback_performer,
            )
            if is_video_like
            else None
        )

        await _safe_edit(status_msg, tr(lang, "status_recognizing"))
        track = await shazam_service.recognize(local_path, work_dir)
        await _deliver_track_or_fallback(
            message=message,
            status_msg=status_msg,
            media_path=local_path,
            work_dir=work_dir,
            settings=settings,
            lang=lang,
            track=track,
            fallback_title=fallback_title,
            fallback_performer=fallback_performer,
            allow_fallback_audio=is_video_like,
            original_source=cached,
        )
    except MediaError as exc:
        await _safe_edit(status_msg, f"❌ {html.escape(_format_media_error(lang, exc))}")
    except TelegramBadRequest as exc:
        logger.warning("TelegramBadRequest while downloading file: %s", exc)
        await _safe_edit(status_msg, tr(lang, "tg_download_failed"))
    except Exception:
        logger.exception("Unexpected error processing Telegram media")
        await _safe_edit(status_msg, tr(lang, "unexpected_media_error"))
    finally:
        cleanup_dir(work_dir)


@router.callback_query(F.data.startswith("s_page:"))
async def callback_search_page(
    callback: CallbackQuery,
    lang_store: LanguageStore,
) -> None:
    if not callback.message or not callback.data:
        return
    lang = _resolve_lang(lang_store, callback.from_user)
    parts = callback.data.split(":", 2)
    if len(parts) != 3:
        await callback.answer(tr(lang, "cb_invalid_choice"), show_alert=True)
        return
    _, token, page_raw = parts
    session = search_cache.get(token)
    if not session:
        await callback.answer(tr(lang, "cb_search_expired"), show_alert=True)
        return
    try:
        page = int(page_raw)
    except ValueError:
        await callback.answer(tr(lang, "cb_invalid_choice"), show_alert=True)
        return

    page_text, keyboard = _render_search_page(session, token=token, page=page)
    await callback.answer()
    try:
        await callback.message.edit_text(
            page_text,
            reply_markup=keyboard,
            disable_web_page_preview=True,
        )
    except TelegramBadRequest:
        pass


@router.callback_query(F.data == "s_close")
async def callback_search_close(callback: CallbackQuery) -> None:
    await callback.answer()
    if callback.message:
        await _safe_delete(callback.message)


@router.callback_query(F.data.startswith("s_noop:"))
async def callback_search_noop(
    callback: CallbackQuery,
    lang_store: LanguageStore,
) -> None:
    lang = _resolve_lang(lang_store, callback.from_user)
    kind = callback.data.split(":", 1)[1] if callback.data else ""
    key = "cb_first_page" if kind == "first" else "cb_last_page"
    await callback.answer(tr(lang, key))


@router.callback_query(F.data.startswith("dl_yt:"))
async def callback_download_yt(
    callback: CallbackQuery,
    settings: Settings,
    lang_store: LanguageStore,
) -> None:
    if not callback.message or not callback.data:
        return
    lang = _resolve_lang(lang_store, callback.from_user)
    video_id = callback.data.split(":", 1)[1].strip()
    if not video_id:
        await callback.answer(tr(lang, "cb_invalid_choice"), show_alert=True)
        return

    await callback.answer(tr(lang, "cb_downloading"))
    status_msg = await callback.message.answer(tr(lang, "status_downloading_mp3"))
    work_dir = create_work_dir(settings.temp_dir, prefix="yt_dl_")
    try:
        audio = await download_mp3_from_url(
            url=f"https://www.youtube.com/watch?v={video_id}",
            work_dir=work_dir,
            cookies_file=settings.cookies_file,
            max_duration=settings.max_duration_seconds,
        )
        await _send_audio_file(callback.message, audio, settings.max_telegram_upload_bytes)
        await _safe_delete(status_msg)
    except MediaError as exc:
        await _safe_edit(status_msg, f"❌ {html.escape(_format_media_error(lang, exc))}")
    except Exception:
        logger.exception("Error downloading selected YouTube track: %s", video_id)
        await _safe_edit(status_msg, tr(lang, "unexpected_download_error"))
    finally:
        cleanup_dir(work_dir)


@router.callback_query(F.data.startswith("orig:"))
async def callback_download_original(
    callback: CallbackQuery,
    bot: Bot,
    settings: Settings,
    lang_store: LanguageStore,
) -> None:
    if not callback.message or not callback.data:
        return
    lang = _resolve_lang(lang_store, callback.from_user)
    token = callback.data.split(":", 1)[1].strip()
    cached = source_cache.get(token)
    if not cached:
        await callback.answer(tr(lang, "cb_expired"), show_alert=True)
        return

    await callback.answer(tr(lang, "cb_preparing_original"))
    status_msg = await callback.message.answer(tr(lang, "status_extracting_original"))
    work_dir = create_work_dir(settings.temp_dir, prefix="orig_")
    try:
        if cached.kind == "url":
            audio = await download_mp3_from_url(
                url=cached.value,
                work_dir=work_dir,
                cookies_file=settings.cookies_file,
                max_duration=settings.max_duration_seconds,
                title=cached.title,
                performer=cached.performer,
            )
        else:
            tg_file = await bot.get_file(cached.value)
            if not tg_file.file_path:
                raise MediaError("err_tg_file_path")
            raw_path = work_dir / "raw_video.mp4"
            await bot.download_file(tg_file.file_path, destination=raw_path)
            fallback_title = cached.title or tr(lang, "default_video_audio_title")
            mp3_path = await convert_to_mp3(
                raw_path,
                work_dir / "original_audio.mp3",
                title=fallback_title,
                performer=cached.performer,
            )
            audio = DownloadedAudio(
                file_path=mp3_path,
                title=fallback_title,
                performer=cached.performer,
                duration=None,
                thumbnail_path=None,
            )

        await _send_audio_file(callback.message, audio, settings.max_telegram_upload_bytes)
        await _safe_delete(status_msg)
    except MediaError as exc:
        await _safe_edit(status_msg, f"❌ {html.escape(_format_media_error(lang, exc))}")
    except Exception:
        logger.exception("Error extracting original audio for token %s", token)
        await _safe_edit(status_msg, tr(lang, "unexpected_original_error"))
    finally:
        cleanup_dir(work_dir)

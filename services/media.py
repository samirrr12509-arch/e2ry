import asyncio
import logging
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import aiohttp
import imageio_ffmpeg
import yt_dlp

logger = logging.getLogger(__name__)

URL_REGEX = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
DURATION_REGEX = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}
INSTAGRAM_HOSTS = {
    "instagram.com",
    "www.instagram.com",
    "m.instagram.com",
    "instagr.am",
}


class MediaError(Exception):
    """Foydalanuvchiga tarjima qilinadigan media xatosi."""

    def __init__(self, key: str, **params: object) -> None:
        self.key = key
        self.params = params
        super().__init__(key)


@dataclass(frozen=True)
class DownloadedSource:
    file_path: Path
    title: str
    uploader: str | None
    duration: int | None
    thumbnail_url: str | None
    source_url: str
    platform: str
    has_video: bool


@dataclass(frozen=True)
class DownloadedAudio:
    file_path: Path
    title: str
    performer: str | None
    duration: int | None
    thumbnail_path: Path | None


@dataclass(frozen=True)
class SearchResult:
    video_id: str
    url: str
    title: str
    uploader: str | None
    duration: int | None


def get_ffmpeg_path() -> str:
    """Tizimdagi ffmpeg yoki imageio-ffmpeg ichidagi executable yo'lini qaytaradi."""
    return shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()


def extract_first_url(text: str) -> str | None:
    """Matndan birinchi HTTP/HTTPS havolani ajratib oladi."""
    match = URL_REGEX.search(text or "")
    if not match:
        return None
    return match.group(0).rstrip(".,);!?'\"")


def detect_platform(url: str) -> str | None:
    """Havola YouTube yoki Instagram ekanini aniqlaydi."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return None

    if host in YOUTUBE_HOSTS or host.endswith(".youtube.com"):
        return "youtube"
    if host in INSTAGRAM_HOSTS or host.endswith(".instagram.com"):
        return "instagram"
    return None


def extract_supported_url(text: str) -> tuple[str, str] | None:
    """Matndan qo'llab-quvvatlanadigan (platform, url) juftligini topadi."""
    for match in URL_REGEX.finditer(text or ""):
        url = match.group(0).rstrip(".,);!?'\"")
        platform = detect_platform(url)
        if platform:
            return platform, url
    return None


def sanitize_filename(name: str, max_len: int = 80) -> str:
    """Fayl nomini Windows/Linux uchun xavfsiz ko'rinishga keltiradi."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return (cleaned[:max_len] or "audio").strip()


def format_duration(seconds: int | float | None) -> str:
    """Soniyalarni MM:SS yoki HH:MM:SS formatiga o'tkazadi."""
    if seconds is None:
        return "--:--"
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_short_duration(seconds: int | float | None) -> str:
    """Qidiruv ro'yxati uchun qisqa vaqt formati (3:30, 0:45)."""
    if seconds is None:
        return "--:--"
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:d}:{secs:02d}"


def split_artist_title(raw_title: str, uploader: str | None = None) -> tuple[str | None, str]:
    """YouTube sarlavhasidan ijrochi va qo'shiq nomini ajratib beradi."""
    cleaned = (raw_title or "").strip() or "Audio"
    for sep in (" - ", " – ", " — "):
        if sep in cleaned:
            left, right = cleaned.split(sep, 1)
            left = left.strip()
            right = right.strip()
            if left and right:
                return left, right
    return (uploader.strip() if uploader else None), cleaned


def create_work_dir(base_dir: Path, prefix: str = "job_") -> Path:
    """Vaqtinchalik ishchi katalog yaratadi."""
    base_dir.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=str(base_dir)))


def cleanup_dir(path: Path | None) -> None:
    """Vaqtinchalik katalogni xavfsiz o'chiradi."""
    if path and path.exists():
        shutil.rmtree(path, ignore_errors=True)


async def _run_ffmpeg(args: list[str]) -> tuple[int, str]:
    """ffmpeg buyrug'ini asinxron tarzda ishga tushiradi."""
    process = await asyncio.create_subprocess_exec(
        get_ffmpeg_path(),
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await process.communicate()
    return process.returncode or 0, stderr.decode("utf-8", errors="replace")


async def get_media_duration(file_path: Path) -> float | None:
    """ffmpeg yordamida media fayl davomiyligini (soniyalarda) aniqlaydi."""
    _, stderr = await _run_ffmpeg(["-hide_banner", "-i", str(file_path)])
    match = DURATION_REGEX.search(stderr)
    if not match:
        return None
    hours, minutes, secs = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(secs)


async def extract_audio_sample(
    input_path: Path,
    output_path: Path,
    start_sec: float = 0.0,
    duration_sec: float = 12.0,
) -> Path:
    """Shazam tanib olishi uchun qisqa WAV audio parcha ajratib oladi."""
    args = [
        "-y",
        "-ss",
        f"{max(0.0, start_sec):.2f}",
        "-t",
        f"{max(5.0, duration_sec):.2f}",
        "-i",
        str(input_path),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "44100",
        "-ac",
        "1",
        str(output_path),
    ]
    code, stderr = await _run_ffmpeg(args)
    if code != 0 or not output_path.exists() or output_path.stat().st_size == 0:
        logger.warning("ffmpeg sample error (%s): %s", code, stderr[-400:])
        raise MediaError("err_ffmpeg_sample")
    return output_path


async def convert_to_mp3(
    input_path: Path,
    output_path: Path,
    title: str | None = None,
    performer: str | None = None,
    bitrate: str = "160k",
) -> Path:
    """Istalgan video yoki audio faylni MP3 formatiga o'giradi."""
    args = [
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-acodec",
        "libmp3lame",
        "-b:a",
        bitrate,
        "-threads",
        "0",
    ]
    if title:
        args.extend(["-metadata", f"title={title}"])
    if performer:
        args.extend(["-metadata", f"artist={performer}"])
    args.append(str(output_path))

    code, stderr = await _run_ffmpeg(args)
    if code != 0 or not output_path.exists() or output_path.stat().st_size == 0:
        logger.warning("ffmpeg mp3 convert error (%s): %s", code, stderr[-400:])
        raise MediaError("err_ffmpeg_mp3")
    return output_path


async def download_thumbnail(
    url: str | None,
    output_path: Path,
) -> Path | None:
    """Musiqa muqova rasmini yuklab, Telegram uchun JPEG (<=320px) ko'rinishiga keltiradi."""
    if not url:
        return None
    raw_path = output_path.with_name(f"{output_path.stem}_raw.img")
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                data = await resp.read()
                if not data:
                    return None
                raw_path.write_bytes(data)

        code, _ = await _run_ffmpeg(
            [
                "-y",
                "-i",
                str(raw_path),
                "-vf",
                "scale='min(320,iw)':'min(320,ih)':force_original_aspect_ratio=decrease",
                "-q:v",
                "4",
                str(output_path),
            ]
        )
        if code == 0 and output_path.exists() and 0 < output_path.stat().st_size <= 200 * 1024:
            return output_path
        return None
    except Exception:
        return None
    finally:
        raw_path.unlink(missing_ok=True)


YOUTUBE_CLIENT_FALLBACKS: tuple[list[str] | None, ...] = (
    ["android_sdkless"],
    None,
    ["web_embedded", "tv_downgraded"],
)


def _has_cookie_entries(path: Path) -> bool:
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                return True
    except OSError:
        return False
    return False


def _cleanup_prefixed_files(work_dir: Path, prefix: str) -> None:
    for p in work_dir.iterdir():
        if p.is_file() and p.name.startswith(prefix):
            p.unlink(missing_ok=True)


def _detect_js_runtimes() -> dict[str, dict[str, str | None]] | None:
    runtimes: dict[str, dict[str, str | None]] = {}
    for name in ("deno", "node", "bun", "qjs"):
        path = shutil.which(name)
        if path:
            runtimes[name] = {"path": path}
    return runtimes or None


def _base_ydl_opts(
    cookies_file: Path | None = None,
    youtube_clients: list[str] | None = None,
) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "ffmpeg_location": get_ffmpeg_path(),
        "retries": 2,
        "socket_timeout": 15,
        "concurrent_fragment_downloads": 4,
        "geo_bypass": True,
    }
    js_runtimes = _detect_js_runtimes()
    if js_runtimes:
        opts["js_runtimes"] = js_runtimes
    if cookies_file and cookies_file.exists() and _has_cookie_entries(cookies_file):
        opts["cookiefile"] = str(cookies_file)
    if youtube_clients:
        opts["extractor_args"] = {"youtube": {"player_client": youtube_clients}}
    return opts


def _map_yt_dlp_error(exc: Exception, platform: str | None = None) -> MediaError:
    msg = str(exc).lower()
    if "private" in msg or "login" in msg or "cookies" in msg or "sign in" in msg:
        if platform == "instagram":
            return MediaError("err_ig_private")
        return MediaError("err_private")
    if "unavailable" in msg or "not available" in msg or "removed" in msg:
        return MediaError("err_unavailable")
    if "duration" in msg or "too long" in msg:
        return MediaError("err_duration_generic")
    return MediaError("err_download_failed")


def _find_downloaded_file(work_dir: Path, prefix: str, preferred_ext: str | None = None) -> Path:
    candidates = [
        p for p in work_dir.iterdir()
        if p.is_file() and p.name.startswith(prefix) and not p.name.endswith(".part")
    ]
    if preferred_ext:
        for p in candidates:
            if p.suffix.lower() == preferred_ext:
                return p
    if not candidates:
        raise MediaError("err_file_missing")
    return max(candidates, key=lambda p: p.stat().st_size)


def _info_has_video(info: dict[str, Any], file_path: Path) -> bool:
    if info.get("vcodec") not in (None, "none"):
        return True
    if info.get("width"):
        return True
    for fmt in info.get("requested_formats") or []:
        if fmt.get("vcodec") not in (None, "none"):
            return True
    return file_path.suffix.lower() in {".mp4", ".mkv", ".mov"}


def _sync_download_source(
    url: str,
    platform: str,
    work_dir: Path,
    cookies_file: Path | None,
    max_duration: int,
) -> DownloadedSource:
    def _match_filter(info_dict: dict[str, Any], incomplete: bool = False) -> str | None:
        duration = info_dict.get("duration")
        if duration and duration > max_duration:
            raise MediaError(
                "err_too_long",
                duration=format_duration(duration),
                max_duration=format_duration(max_duration),
            )
        return None

    client_profiles: tuple[list[str] | None, ...] = (
        (None, ["android_sdkless"]) if platform == "youtube" else (None,)
    )
    last_exc: Exception | None = None
    info: dict[str, Any] | None = None

    for clients in client_profiles:
        _cleanup_prefixed_files(work_dir, "source.")
        opts = _base_ydl_opts(cookies_file, youtube_clients=clients)
        opts.update(
            {
                # Bir urinishda Telegram limitiga mos video+audio (yoki katta bo'lsa audio) yuklash
                "format": (
                    "best[ext=mp4][vcodec!=none][acodec!=none][filesize<48M]/"
                    "bestvideo[ext=mp4][height<=720][filesize<38M]+bestaudio[ext=m4a][filesize<10M]/"
                    "best[vcodec!=none][acodec!=none][height<=720][filesize<48M]/"
                    "bestaudio/best"
                ),
                "merge_output_format": "mp4",
                "outtmpl": str(work_dir / "source.%(ext)s"),
                "match_filter": _match_filter,
            }
        )

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                extracted = ydl.extract_info(url, download=True)
                if not extracted:
                    raise MediaError("err_no_info")
                if "entries" in extracted and extracted["entries"]:
                    extracted = next((e for e in extracted["entries"] if e), None) or extracted
                info = extracted
            break
        except MediaError:
            raise
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "yt-dlp source download failed (clients=%s) for %s: %s",
                clients,
                url,
                exc,
            )

    if info is None:
        assert last_exc is not None
        raise _map_yt_dlp_error(last_exc, platform) from last_exc

    downloaded_path = _find_downloaded_file(work_dir, "source.")
    dur = info.get("duration")
    return DownloadedSource(
        file_path=downloaded_path,
        title=(info.get("title") or "Video").strip(),
        uploader=info.get("uploader") or info.get("channel"),
        duration=int(dur) if dur else None,
        thumbnail_url=info.get("thumbnail"),
        source_url=url,
        platform=platform,
        has_video=_info_has_video(info, downloaded_path),
    )


async def download_source_media(
    url: str,
    platform: str,
    work_dir: Path,
    cookies_file: Path | None = None,
    max_duration: int = 900,
) -> DownloadedSource:
    """Instagram yoki YouTube havolasidan video/audio manbasini bir o'tishda yuklaydi."""
    return await asyncio.to_thread(
        _sync_download_source, url, platform, work_dir, cookies_file, max_duration
    )


def _sync_download_mp3(
    target: str,
    work_dir: Path,
    file_stem: str,
    cookies_file: Path | None,
    max_duration: int,
    title_override: str | None,
    performer_override: str | None,
) -> tuple[Path, str, str | None, int | None, str | None]:
    del file_stem  # Diskda xavfsiz qat'iy shablon (track.*) ishlatiladi
    is_search = target.startswith("ytsearch")
    is_youtube = is_search or detect_platform(target) == "youtube"
    client_profiles: tuple[list[str] | None, ...] = (
        YOUTUBE_CLIENT_FALLBACKS if is_youtube else (None,)
    )

    last_exc: Exception | None = None
    mp3_path: Path | None = None
    chosen_info: dict[str, Any] = {}

    for clients in client_profiles:
        _cleanup_prefixed_files(work_dir, "track.")
        attempt_info: dict[str, Any] = {}

        def _match_filter(info_dict: dict[str, Any], incomplete: bool = False) -> str | None:
            if incomplete:
                return None
            if info_dict.get("is_live") or info_dict.get("live_status") == "is_live":
                if is_search:
                    return "Skipping live stream"
                raise MediaError("err_duration_generic")
            duration = info_dict.get("duration")
            if duration and duration > max_duration:
                if is_search:
                    return f"Skipping long track ({duration}s)"
                raise MediaError(
                    "err_too_long",
                    duration=format_duration(duration),
                    max_duration=format_duration(max_duration),
                )
            attempt_info.clear()
            attempt_info.update(info_dict)
            return None

        opts = _base_ydl_opts(cookies_file, youtube_clients=clients)
        opts.update(
            {
                "format": "bestaudio/best",
                "outtmpl": str(work_dir / "track.%(ext)s"),
                "match_filter": _match_filter,
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": "160",
                    }
                ],
            }
        )
        if is_search:
            opts["max_downloads"] = 1
            opts["ignoreerrors"] = True

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=True)
                if info and not attempt_info:
                    if "entries" in info and info["entries"]:
                        attempt_info = next((e for e in info["entries"] if e), {}) or {}
                    else:
                        attempt_info = info
        except MediaError:
            raise
        except yt_dlp.utils.MaxDownloadsReached:
            pass
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "yt-dlp mp3 download failed (clients=%s) for %s: %s",
                clients,
                target,
                exc,
            )
            continue

        try:
            candidate_mp3 = _find_downloaded_file(work_dir, "track.", preferred_ext=".mp3")
            if candidate_mp3.suffix.lower() != ".mp3":
                raise MediaError("err_file_missing")
            mp3_path = candidate_mp3
            chosen_info = attempt_info
            break
        except MediaError as exc:
            last_exc = exc
            logger.warning(
                "yt-dlp produced no MP3 (clients=%s) for %s",
                clients,
                target,
            )

    if mp3_path is None:
        if isinstance(last_exc, MediaError):
            raise last_exc
        if last_exc is not None:
            raise _map_yt_dlp_error(last_exc) from last_exc
        raise MediaError("err_file_missing")

    yt_track = chosen_info.get("track")
    yt_artist = chosen_info.get("artist")
    raw_title = (chosen_info.get("title") or "Audio").strip()
    uploader = chosen_info.get("uploader") or chosen_info.get("channel")

    if title_override:
        final_title = title_override
        final_performer = performer_override or yt_artist or uploader
    elif yt_track:
        final_title = str(yt_track).strip()
        final_performer = performer_override or (str(yt_artist).strip() if yt_artist else uploader)
    else:
        parsed_artist, parsed_title = split_artist_title(raw_title, uploader)
        final_title = parsed_title
        final_performer = performer_override or parsed_artist

    final_duration = int(chosen_info["duration"]) if chosen_info.get("duration") else None
    thumb_url = chosen_info.get("thumbnail")
    return mp3_path, final_title, final_performer, final_duration, thumb_url


async def download_mp3_by_query(
    query: str,
    work_dir: Path,
    title: str | None = None,
    performer: str | None = None,
    cover_url: str | None = None,
    cookies_file: Path | None = None,
    max_duration: int = 900,
) -> DownloadedAudio:
    """Qo'shiq nomi bo'yicha YouTube'dan to'liq MP3 yuklab beradi."""
    search_target = f"ytsearch5:{query}"
    stem = f"{performer} - {title}" if performer and title else query

    # Muqova rasmi va MP3 ni parallel yuklab olamiz
    mp3_task = asyncio.to_thread(
        _sync_download_mp3,
        search_target,
        work_dir,
        stem,
        cookies_file,
        max_duration,
        title,
        performer,
    )
    cover_task = download_thumbnail(cover_url, work_dir / "cover.jpg") if cover_url else None

    if cover_task:
        (mp3_path, found_title, found_performer, duration, yt_thumb), thumb_path = await asyncio.gather(
            mp3_task, cover_task
        )
    else:
        mp3_path, found_title, found_performer, duration, yt_thumb = await mp3_task
        thumb_path = None

    if thumb_path is None and yt_thumb:
        thumb_path = await download_thumbnail(yt_thumb, work_dir / "cover.jpg")

    return DownloadedAudio(
        file_path=mp3_path,
        title=found_title,
        performer=found_performer,
        duration=duration,
        thumbnail_path=thumb_path,
    )


async def download_mp3_from_url(
    url: str,
    work_dir: Path,
    cookies_file: Path | None = None,
    max_duration: int = 900,
    title: str | None = None,
    performer: str | None = None,
) -> DownloadedAudio:
    """YouTube yoki Instagram havolasidan to'g'ridan-to'g'ri MP3 yuklab oladi."""
    stem = f"{performer} - {title}" if performer and title else "audio"
    mp3_path, found_title, found_performer, duration, yt_thumb = await asyncio.to_thread(
        _sync_download_mp3,
        url,
        work_dir,
        stem,
        cookies_file,
        max_duration,
        title,
        performer,
    )
    thumb_path = await download_thumbnail(yt_thumb, work_dir / "cover.jpg")
    return DownloadedAudio(
        file_path=mp3_path,
        title=found_title,
        performer=found_performer,
        duration=duration,
        thumbnail_path=thumb_path,
    )


def _sync_search_tracks(
    query: str,
    limit: int,
    cookies_file: Path | None,
) -> list[SearchResult]:
    opts = _base_ydl_opts(cookies_file)
    opts["extract_flat"] = "in_playlist"
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    except Exception as exc:
        logger.warning("yt-dlp search failed for %s: %s", query, exc)
        return []

    results: list[SearchResult] = []
    for entry in (info or {}).get("entries") or []:
        if not entry:
            continue
        if entry.get("is_live") or entry.get("live_status") == "is_live":
            continue
        vid = entry.get("id")
        if not vid:
            continue
        url = entry.get("url") or f"https://www.youtube.com/watch?v={vid}"
        if not str(url).startswith("http"):
            url = f"https://www.youtube.com/watch?v={vid}"
        dur = entry.get("duration")
        results.append(
            SearchResult(
                video_id=str(vid),
                url=str(url),
                title=(entry.get("title") or "Nomsiz trek").strip(),
                uploader=entry.get("uploader") or entry.get("channel"),
                duration=int(dur) if dur else None,
            )
        )
    return results


async def search_youtube_tracks(
    query: str,
    limit: int = 5,
    cookies_file: Path | None = None,
) -> list[SearchResult]:
    """Matnli so'rov bo'yicha YouTube'dan treklarni qidiradi."""
    return await asyncio.to_thread(_sync_search_tracks, query, limit, cookies_file)

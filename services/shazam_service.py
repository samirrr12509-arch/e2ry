import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shazamio import Shazam

from services.media import extract_audio_sample, get_media_duration

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TrackInfo:
    title: str
    artist: str
    album: str | None = None
    genre: str | None = None
    release_year: str | None = None
    cover_url: str | None = None
    shazam_url: str | None = None
    apple_music_url: str | None = None

    @property
    def search_query(self) -> str:
        return f"{self.artist} - {self.title}".strip(" -")


def parse_shazam_response(data: dict[str, Any] | None) -> TrackInfo | None:
    """Shazam API javobidan TrackInfo ajratib oladi."""
    if not data:
        return None
    track = data.get("track")
    if not isinstance(track, dict):
        return None

    title = (track.get("title") or "").strip()
    artist = (track.get("subtitle") or "").strip()
    if not title:
        return None

    images = track.get("images") or {}
    cover_url = (
        images.get("coverarthq")
        or images.get("coverart")
        or images.get("background")
    )

    genres = track.get("genres") or {}
    genre = genres.get("primary")

    album: str | None = None
    release_year: str | None = None
    for section in track.get("sections") or []:
        if section.get("type") == "SONG":
            for meta in section.get("metadata") or []:
                meta_title = (meta.get("title") or "").lower()
                text = (meta.get("text") or "").strip()
                if not text:
                    continue
                if meta_title == "album":
                    album = text
                elif meta_title == "released":
                    release_year = text

    apple_music_url: str | None = None
    hub = track.get("hub") or {}
    for option in hub.get("options") or []:
        for action in option.get("actions") or []:
            uri = action.get("uri")
            if uri and "music.apple.com" in uri:
                apple_music_url = uri
                break
        if apple_music_url:
            break

    return TrackInfo(
        title=title,
        artist=artist,
        album=album,
        genre=genre,
        release_year=release_year,
        cover_url=cover_url,
        shazam_url=track.get("url"),
        apple_music_url=apple_music_url,
    )


def _pick_sample_offsets(duration: float | None) -> list[tuple[float, float]]:
    """Audio davomiyligiga qarab Shazam uchun tezkor kesim vaqtlarini tanlaydi."""
    if duration is None or duration <= 22:
        return [(0.0, 12.0)]
    if duration <= 60:
        return [(8.0, 12.0), (0.0, 12.0)]
    return [(15.0, 12.0), (45.0, 12.0), (0.0, 12.0)]


class ShazamService:
    """Shazam ulanishini qayta ishlatib tezkor tanib olishni ta'minlaydi."""

    def __init__(self) -> None:
        self._client: Shazam | None = None

    def _get_client(self) -> Shazam:
        if self._client is None:
            self._client = Shazam()
        return self._client

    async def recognize(self, media_path: Path, work_dir: Path) -> TrackInfo | None:
        duration = await get_media_duration(media_path)
        offsets = _pick_sample_offsets(duration)
        shazam = self._get_client()

        for idx, (start_sec, clip_len) in enumerate(offsets):
            sample_path = work_dir / f"shazam_sample_{idx}.wav"
            try:
                await extract_audio_sample(
                    media_path,
                    sample_path,
                    start_sec=start_sec,
                    duration_sec=clip_len,
                )
                result = await shazam.recognize(sample_path)
            except Exception as exc:
                logger.warning("Shazam sample %d failed: %s", idx, exc)
                continue

            track = parse_shazam_response(result)
            if track:
                return track
        return None

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None


async def recognize_media_file(media_path: Path, work_dir: Path) -> TrackInfo | None:
    """Bir martalik Shazam tanib olish funksiyasi."""
    service = ShazamService()
    try:
        return await service.recognize(media_path, work_dir)
    finally:
        await service.close()

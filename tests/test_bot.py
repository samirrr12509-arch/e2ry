import math
import os
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bot.handlers import (
    CachedSource,
    SearchCache,
    SearchSession,
    SourceCache,
    _extract_telegram_media,
    _format_media_error,
    _format_track_caption,
    _render_search_page,
)
from bot.i18n import SUPPORTED_LANGS, TEXTS, LanguageStore, tr
from bot.keyboards import (
    build_language_keyboard,
    build_paginated_search_keyboard,
    build_search_keyboard,
    build_track_keyboard,
)
from config import load_settings
from services.media import (
    MediaError,
    SearchResult,
    _info_has_video,
    convert_to_mp3,
    detect_platform,
    extract_audio_sample,
    extract_first_url,
    extract_supported_url,
    format_duration,
    format_short_duration,
    get_media_duration,
    sanitize_filename,
    split_artist_title,
)
from services.shazam_service import TrackInfo, _pick_sample_offsets, parse_shazam_response


def _write_test_wav(path: Path, duration_sec: float = 2.0, sample_rate: int = 44100) -> None:
    total_frames = int(duration_sec * sample_rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(total_frames):
            val = int(12000 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


class MediaHelpersTests(unittest.TestCase):
    def test_detect_platform_and_extract_supported_url(self) -> None:
        self.assertEqual(detect_platform("https://www.instagram.com/reel/ABC123/"), "instagram")
        self.assertEqual(detect_platform("https://instagr.am/p/XYZ/"), "instagram")
        self.assertEqual(detect_platform("https://youtu.be/dQw4w9WgXcQ"), "youtube")
        self.assertEqual(detect_platform("https://youtube.com/shorts/abc123"), "youtube")
        self.assertEqual(detect_platform("https://music.youtube.com/watch?v=123"), "youtube")
        self.assertIsNone(detect_platform("https://tiktok.com/@user/video/123"))

        self.assertEqual(
            extract_supported_url("Mana shu video: https://www.instagram.com/reel/C123/ zo'r ekan!"),
            ("instagram", "https://www.instagram.com/reel/C123/"),
        )
        self.assertEqual(
            extract_supported_url("Ko'ring https://youtu.be/abc123?si=1."),
            ("youtube", "https://youtu.be/abc123?si=1"),
        )
        self.assertIsNone(extract_supported_url("https://example.com/music"))
        self.assertEqual(extract_first_url("Sayt: https://example.com/a,"), "https://example.com/a")

    def test_sanitize_filename_and_format_duration(self) -> None:
        self.assertEqual(sanitize_filename('A<>:"/\\|?*B. '), "A_________B")
        self.assertEqual(format_duration(None), "--:--")
        self.assertEqual(format_duration(65), "01:05")
        self.assertEqual(format_duration(3661), "1:01:01")
        self.assertEqual(format_short_duration(None), "--:--")
        self.assertEqual(format_short_duration(45), "0:45")
        self.assertEqual(format_short_duration(210), "3:30")
        self.assertEqual(split_artist_title("Shahzoda - Tilayman", "RizaNova"), ("Shahzoda", "Tilayman"))
        self.assertEqual(split_artist_title("Tilayman", "Shahzoda"), ("Shahzoda", "Tilayman"))
        self.assertTrue(_info_has_video({"vcodec": "avc1"}, Path("v.mp4")))
        self.assertFalse(_info_has_video({"vcodec": "none"}, Path("a.m4a")))


class ShazamParsingTests(unittest.TestCase):
    def test_parse_shazam_response(self) -> None:
        payload = {
            "track": {
                "title": "Blinding Lights",
                "subtitle": "The Weeknd",
                "url": "https://www.shazam.com/track/123",
                "images": {"coverarthq": "https://img.example/cover.jpg"},
                "genres": {"primary": "Pop"},
                "sections": [
                    {
                        "type": "SONG",
                        "metadata": [
                            {"title": "Album", "text": "After Hours"},
                            {"title": "Released", "text": "2019"},
                        ],
                    }
                ],
                "hub": {
                    "options": [
                        {"actions": [{"uri": "https://music.apple.com/track/123"}]}
                    ]
                },
            }
        }
        track = parse_shazam_response(payload)
        self.assertIsNotNone(track)
        assert track is not None
        self.assertEqual(track.title, "Blinding Lights")
        self.assertEqual(track.artist, "The Weeknd")
        self.assertEqual(track.album, "After Hours")
        self.assertEqual(track.genre, "Pop")
        self.assertEqual(track.release_year, "2019")
        self.assertEqual(track.cover_url, "https://img.example/cover.jpg")
        self.assertEqual(track.shazam_url, "https://www.shazam.com/track/123")
        self.assertEqual(track.apple_music_url, "https://music.apple.com/track/123")
        self.assertEqual(track.search_query, "The Weeknd - Blinding Lights")

    def test_parse_shazam_empty(self) -> None:
        self.assertIsNone(parse_shazam_response({}))
        self.assertIsNone(parse_shazam_response({"matches": []}))
        self.assertEqual(_pick_sample_offsets(15), [(0.0, 12.0)])
        self.assertEqual(_pick_sample_offsets(45), [(8.0, 12.0), (0.0, 12.0)])
        self.assertEqual(_pick_sample_offsets(120), [(15.0, 12.0), (45.0, 12.0), (0.0, 12.0)])


class FFmpegIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_ffmpeg_duration_sample_and_mp3_conversion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src_wav = tmp_dir / "tone.wav"
            sample_wav = tmp_dir / "sample.wav"
            out_mp3 = tmp_dir / "out.mp3"

            _write_test_wav(src_wav, duration_sec=6.0)
            dur = await get_media_duration(src_wav)
            self.assertIsNotNone(dur)
            assert dur is not None
            self.assertAlmostEqual(dur, 6.0, delta=0.2)

            await extract_audio_sample(src_wav, sample_wav, start_sec=1.0, duration_sec=5.0)
            self.assertTrue(sample_wav.exists())
            self.assertGreater(sample_wav.stat().st_size, 1000)

            await convert_to_mp3(src_wav, out_mp3, title="Test", performer="Bot")
            self.assertTrue(out_mp3.exists())
            self.assertGreater(out_mp3.stat().st_size, 1000)


class BotHandlersAndConfigTests(unittest.TestCase):
    def test_source_cache_eviction(self) -> None:
        cache = SourceCache(max_size=2)
        t1 = cache.put(CachedSource(kind="url", value="u1"))
        t2 = cache.put(CachedSource(kind="url", value="u2"))
        t3 = cache.put(CachedSource(kind="url", value="u3"))
        self.assertIsNone(cache.get(t1))
        self.assertEqual(cache.get(t2), CachedSource(kind="url", value="u2"))
        self.assertEqual(cache.get(t3), CachedSource(kind="url", value="u3"))

    def test_caption_escaping_and_keyboards(self) -> None:
        track = TrackInfo(
            title="Rock & <Roll>",
            artist="DJ <A>",
            shazam_url="https://shazam.com/t/1",
            apple_music_url="https://music.apple.com/t/1",
        )
        caption = _format_track_caption(track, lang="uz")
        self.assertIn("Rock &amp; &lt;Roll&gt;", caption)
        self.assertIn("DJ &lt;A&gt;", caption)

        caption_ru = _format_track_caption(track, lang="ru")
        self.assertIn("Исполнитель", caption_ru)

        caption_en = _format_track_caption(track, lang="en")
        self.assertIn("Artist", caption_en)

        kb = build_track_keyboard(track, lang="ru", original_token="tok123")
        self.assertIsNotNone(kb)
        assert kb is not None
        self.assertEqual(len(kb.inline_keyboard), 2)
        self.assertEqual(kb.inline_keyboard[1][0].callback_data, "orig:tok123")
        self.assertIn("оригинальное", kb.inline_keyboard[1][0].text)

        lang_kb = build_language_keyboard()
        self.assertEqual(len(lang_kb.inline_keyboard[0]), 3)

        search_kb = build_search_keyboard(
            [SearchResult(video_id="vid1", url="https://youtu.be/vid1", title="Song", uploader="Artist", duration=185)]
        )
        self.assertEqual(search_kb.inline_keyboard[0][0].callback_data, "dl_yt:vid1")

        items = [
            SearchResult(video_id=f"v{i}", url=f"https://youtu.be/v{i}", title=f"Track {i}", uploader="Art", duration=210)
            for i in range(1, 13)
        ]
        sc = SearchCache(max_size=2)
        tok = sc.put("Tilayman", items)
        self.assertIsNotNone(sc.get(tok))
        text_p0, kb_p0 = _render_search_page(SearchSession(query="Tilayman", results=tuple(items)), token=tok, page=0)
        self.assertIn("🔍 Tilayman", text_p0)
        self.assertIn("<b>1.</b> Track 1 <b>3:30</b>", text_p0)
        self.assertIn("<b>10.</b> Track 10 <b>3:30</b>", text_p0)
        self.assertNotIn("Track 11", text_p0)
        self.assertEqual([b.text for b in kb_p0.inline_keyboard[0]], ["1", "2", "3", "4", "5"])
        self.assertEqual([b.text for b in kb_p0.inline_keyboard[1]], ["6", "7", "8", "9", "10"])
        self.assertEqual([b.text for b in kb_p0.inline_keyboard[2]], ["⬅️", "❌", "➡️"])
        self.assertEqual(kb_p0.inline_keyboard[2][0].callback_data, "s_noop:first")
        self.assertEqual(kb_p0.inline_keyboard[2][2].callback_data, f"s_page:{tok}:1")

        text_p1, kb_p1 = _render_search_page(SearchSession(query="Tilayman", results=tuple(items)), token=tok, page=1)
        self.assertIn("<b>11.</b> Track 11 <b>3:30</b>", text_p1)
        self.assertEqual([b.text for b in kb_p1.inline_keyboard[0]], ["11", "12"])
        self.assertEqual(kb_p1.inline_keyboard[1][0].callback_data, f"s_page:{tok}:0")
        self.assertEqual(kb_p1.inline_keyboard[1][2].callback_data, "s_noop:last")

        paginated = build_paginated_search_keyboard(items[:3], token="t", page=0, total_pages=1, start_index=1)
        self.assertEqual(len(paginated.inline_keyboard), 2)

    def test_i18n_completeness_and_language_store(self) -> None:
        base_keys = set(TEXTS["uz"].keys())
        for lang in SUPPORTED_LANGS:
            self.assertEqual(set(TEXTS[lang].keys()), base_keys)

        with tempfile.TemporaryDirectory() as tmp:
            store = LanguageStore(Path(tmp) / "langs.db")
            self.assertEqual(store.get(101, "ru-RU"), "ru")
            self.assertEqual(store.get(102, "en"), "en")
            self.assertEqual(store.get(103, "fr"), "uz")

            store.set(101, "en")
            store2 = LanguageStore(Path(tmp) / "langs.db")
            self.assertEqual(store2.get(101, "ru"), "en")

        err = MediaError("err_too_long", duration="20:00", max_duration="15:00")
        self.assertIn("20:00", _format_media_error("ru", err))
        self.assertIn("20:00", tr("en", "err_too_long", duration="20:00", max_duration="15:00"))

    def test_extract_telegram_media_variants(self) -> None:
        msg_video = SimpleNamespace(
            video=SimpleNamespace(file_id="v1", file_size=100),
            video_note=None,
            voice=None,
            audio=None,
            document=None,
        )
        self.assertEqual(_extract_telegram_media(msg_video), ("v1", ".mp4", True, "label_video"))

        msg_voice = SimpleNamespace(
            video=None,
            video_note=None,
            voice=SimpleNamespace(file_id="vo1", file_size=100),
            audio=None,
            document=None,
        )
        self.assertEqual(_extract_telegram_media(msg_voice), ("vo1", ".ogg", False, "label_voice"))

        msg_pdf = SimpleNamespace(
            video=None,
            video_note=None,
            voice=None,
            audio=None,
            document=SimpleNamespace(file_id="d1", mime_type="application/pdf", file_name="doc.pdf"),
        )
        self.assertIsNone(_extract_telegram_media(msg_pdf))

    def test_load_settings_validation(self) -> None:
        with patch.dict(os.environ, {"BOT_TOKEN": "your_telegram_bot_token_here"}, clear=False):
            with self.assertRaises(ValueError):
                load_settings()

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {
                    "BOT_TOKEN": "12345:valid_token",
                    "DATA_DIR": tmp,
                    "COOKIES_CONTENT": "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tPREF\t1",
                },
                clear=False,
            ):
                settings = load_settings()
                self.assertEqual(settings.bot_token, "12345:valid_token")
                self.assertEqual(settings.db_path, Path(tmp) / "user_settings.db")
                self.assertIsNotNone(settings.cookies_file)
                assert settings.cookies_file is not None
                self.assertTrue(settings.cookies_file.exists())

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {
                    "BOT_TOKEN": "12345:valid_token",
                    "DATA_DIR": tmp,
                    "COOKIES_CONTENT": "# Netscape HTTP Cookie File",
                },
                clear=False,
            ):
                settings = load_settings()
                self.assertIsNone(settings.cookies_file)


if __name__ == "__main__":
    unittest.main()

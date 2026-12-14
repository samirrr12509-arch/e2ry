from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.i18n import LANG_LABELS, SUPPORTED_LANGS, tr
from services.media import SearchResult, format_duration
from services.shazam_service import TrackInfo


def build_language_keyboard() -> InlineKeyboardMarkup:
    """Til tanlash tugmalarini yasaydi."""
    buttons = [
        InlineKeyboardButton(text=LANG_LABELS[code], callback_data=f"lang:{code}")
        for code in SUPPORTED_LANGS
    ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def build_start_keyboard(lang: str) -> InlineKeyboardMarkup:
    """Bosh sahifa uchun tilni o'zgartirish tugmasini yasaydi."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=tr(lang, "btn_change_lang"),
                    callback_data="open_lang",
                )
            ]
        ]
    )


def build_track_keyboard(
    track: TrackInfo,
    lang: str = "uz",
    original_token: str | None = None,
) -> InlineKeyboardMarkup | None:
    """Aniqlangan trek uchun inline tugmalar yasaydi."""
    rows: list[list[InlineKeyboardButton]] = []

    link_row: list[InlineKeyboardButton] = []
    if track.shazam_url:
        link_row.append(InlineKeyboardButton(text=tr(lang, "btn_shazam"), url=track.shazam_url))
    if track.apple_music_url:
        link_row.append(
            InlineKeyboardButton(text=tr(lang, "btn_apple_music"), url=track.apple_music_url)
        )
    if link_row:
        rows.append(link_row)

    if original_token:
        rows.append(
            [
                InlineKeyboardButton(
                    text=tr(lang, "btn_original_audio"),
                    callback_data=f"orig:{original_token}",
                )
            ]
        )

    if not rows:
        return None
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_search_keyboard(results: list[SearchResult]) -> InlineKeyboardMarkup:
    """YouTube qidiruv natijalari uchun tanlash tugmalarini yasaydi."""
    rows: list[list[InlineKeyboardButton]] = []
    for item in results:
        dur = format_duration(item.duration)
        label = f"🎵 {item.title[:44]} ({dur})"
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"dl_yt:{item.video_id}",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_paginated_search_keyboard(
    page_items: list[SearchResult],
    token: str,
    page: int,
    total_pages: int,
    start_index: int = 1,
) -> InlineKeyboardMarkup:
    """Rasmdagidek 1..10 raqamli tugmalar va sahifalash panelini yasaydi."""
    rows: list[list[InlineKeyboardButton]] = []
    current_row: list[InlineKeyboardButton] = []
    for offset, item in enumerate(page_items, start=start_index):
        current_row.append(
            InlineKeyboardButton(
                text=str(offset),
                callback_data=f"dl_yt:{item.video_id}",
            )
        )
        if len(current_row) == 5:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)

    prev_cb = f"s_page:{token}:{page - 1}" if page > 0 else "s_noop:first"
    next_cb = f"s_page:{token}:{page + 1}" if page + 1 < total_pages else "s_noop:last"
    rows.append(
        [
            InlineKeyboardButton(text="⬅️", callback_data=prev_cb),
            InlineKeyboardButton(text="❌", callback_data="s_close"),
            InlineKeyboardButton(text="➡️", callback_data=next_cb),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)

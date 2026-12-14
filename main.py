import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from bot.handlers import router
from bot.i18n import SUPPORTED_LANGS, LanguageStore, tr
from config import load_settings
from services.shazam_service import ShazamService


def _build_commands(lang: str) -> list[BotCommand]:
    return [
        BotCommand(command="start", description=tr(lang, "cmd_start_desc")),
        BotCommand(command="help", description=tr(lang, "cmd_help_desc")),
        BotCommand(command="lang", description=tr(lang, "cmd_lang_desc")),
    ]


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    try:
        settings = load_settings()
    except ValueError as exc:
        logging.error("%s", exc)
        sys.exit(1)

    lang_store = LanguageStore(settings.db_path)
    shazam_service = ShazamService()

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(router)

    await bot.set_my_commands(_build_commands("uz"))
    for lang in SUPPORTED_LANGS:
        await bot.set_my_commands(_build_commands(lang), language_code=lang)

    logging.info("Shazam Music Bot ishga tushdi...")
    try:
        await dp.start_polling(
            bot,
            settings=settings,
            lang_store=lang_store,
            shazam_service=shazam_service,
        )
    finally:
        await shazam_service.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

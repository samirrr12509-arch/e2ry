import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    bot_token: str
    cookies_file: Path | None
    temp_dir: Path
    db_path: Path
    max_duration_seconds: int
    max_telegram_download_bytes: int = 20 * 1024 * 1024
    max_telegram_upload_bytes: int = 49 * 1024 * 1024


def _has_cookie_entries(path: Path) -> bool:
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                return True
    except OSError:
        return False
    return False


def load_settings() -> Settings:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token == "your_telegram_bot_token_here":
        raise ValueError(
            "BOT_TOKEN topilmadi! .env faylini yarating va @BotFather dan olingan tokenni kiriting."
        )

    temp_dir = BASE_DIR / "temp"
    temp_dir.mkdir(parents=True, exist_ok=True)

    data_dir_env = os.getenv("DATA_DIR", "").strip()
    if data_dir_env:
        data_dir = Path(data_dir_env)
        if not data_dir.is_absolute():
            data_dir = BASE_DIR / data_dir
        data_dir.mkdir(parents=True, exist_ok=True)
    else:
        data_dir = BASE_DIR

    cookies_env = os.getenv("COOKIES_FILE", "").strip()
    cookies_content = os.getenv("COOKIES_CONTENT", "").strip()
    cookies_path: Path | None = None
    if cookies_env:
        candidate = Path(cookies_env)
        if not candidate.is_absolute():
            candidate = BASE_DIR / candidate
        if candidate.exists() and _has_cookie_entries(candidate):
            cookies_path = candidate
    elif cookies_content:
        generated_cookies = temp_dir / "cookies_env.txt"
        generated_cookies.write_text(cookies_content + "\n", encoding="utf-8")
        if _has_cookie_entries(generated_cookies):
            cookies_path = generated_cookies
    elif (BASE_DIR / "cookies.txt").exists() and _has_cookie_entries(BASE_DIR / "cookies.txt"):
        cookies_path = BASE_DIR / "cookies.txt"

    max_duration_raw = os.getenv("MAX_DURATION_SECONDS", "900").strip()
    try:
        max_duration = max(30, int(max_duration_raw))
    except ValueError:
        max_duration = 900

    return Settings(
        bot_token=token,
        cookies_file=cookies_path,
        temp_dir=temp_dir,
        db_path=data_dir / "user_settings.db",
        max_duration_seconds=max_duration,
    )

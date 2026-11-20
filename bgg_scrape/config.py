"""Пути проекта и настройки из окружения.

Все секреты (токены, client_secret) читаются из переменных окружения или
из файла ``.env`` в корне проекта и никогда не хранятся в коде.

Файл ``.env`` в git не попадает — для него есть шаблон ``.env.example``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CONFIG_FILE = ROOT / "config.yaml"
BGG_FILE = DATA_DIR / "bgg_data.json"
MATCHES_FILE = DATA_DIR / "matches.json"
ENV_FILE = ROOT / ".env"


def _configure_console() -> None:
    """Не падать на символах вне кодировки консоли (Windows + cp1251)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


_configure_console()


def _load_dotenv(path: Path = ENV_FILE) -> None:
    """Мини-замена python-dotenv: KEY=VALUE, комментарии через #.

    Реальные переменные окружения имеют приоритет над ``.env``.
    """
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_dotenv()

# --- BGG -------------------------------------------------------------------
BGG_USERNAME = os.getenv("BGG_USERNAME", "simakover")
BGG_TOKEN = os.getenv("BGG_TOKEN", "")

# --- VK --------------------------------------------------------------------
VK_CLIENT_ID = os.getenv("VK_CLIENT_ID", "7867126")
VK_CLIENT_SECRET = os.getenv("VK_CLIENT_SECRET", "")
VK_OWNER_ID = int(os.getenv("VK_OWNER_ID", "-114967596"))
VK_API_VERSION = os.getenv("VK_API_VERSION", "5.131")
# Если задан — OAuth-вход не потребуется, скрипт возьмёт готовый токен.
VK_ACCESS_TOKEN = os.getenv("VK_ACCESS_TOKEN", "")

# --- Веб-отчёт --------------------------------------------------------------
WEB_HOST = os.getenv("WEB_HOST", "127.0.0.1")
WEB_PORT = int(os.getenv("WEB_PORT", "8000"))

# Сколько постов VK максимум просматривать за один запуск.
VK_MAX_POSTS = int(os.getenv("VK_MAX_POSTS", "500"))


def ensure_data_dir() -> None:
    """Создаёт папку ``data/``, если её нет."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> dict[str, Any]:
    """Читает ``config.yaml`` (дата последнего запроса к VK API и пр.)."""
    if CONFIG_FILE.is_file():
        data = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return {"last_request_date": 0}


def save_config(config: dict[str, Any]) -> None:
    """Сохраняет ``config.yaml``, сохраняя порядок ключей и юникод."""
    CONFIG_FILE.write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

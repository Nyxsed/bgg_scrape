"""Пути проекта и настройки из окружения.

Все секреты (токены, client_secret) читаются из переменных окружения или
из файла ``config/.env`` и никогда не хранятся в коде.

Файл ``config/.env`` в git не попадает — для него есть шаблон
``config/.env.example``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
BGG_FILE = DATA_DIR / "bgg_data.json"
MATCHES_FILE = DATA_DIR / "matches.json"
ENV_FILE = CONFIG_DIR / ".env"

LAST_REQUEST_DATE_KEY = "LAST_REQUEST_DATE"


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
BGG_USERNAME = os.getenv("BGG_USERNAME", "")
BGG_TOKEN = os.getenv("BGG_TOKEN", "")

# --- VK --------------------------------------------------------------------
VK_CLIENT_ID = os.getenv("VK_CLIENT_ID", "")
VK_CLIENT_SECRET = os.getenv("VK_CLIENT_SECRET", "")
VK_OWNER_ID = int(os.getenv("VK_OWNER_ID", "0") or 0)
VK_API_VERSION = os.getenv("VK_API_VERSION", "5.131")
# Если задан — OAuth-вход не потребуется, скрипт возьмёт готовый токен.
VK_ACCESS_TOKEN = os.getenv("VK_ACCESS_TOKEN", "")
# Сервисный ключ приложения: не истекает, но видит только публичные данные.
# Для wall.get публичной группы его достаточно.
VK_SERVICE_TOKEN = os.getenv("VK_SERVICE_TOKEN", "")

# --- Веб-отчёт --------------------------------------------------------------
WEB_HOST = os.getenv("WEB_HOST", "127.0.0.1")
WEB_PORT = int(os.getenv("WEB_PORT", "8000"))
# Открывать страницу отчёта в браузере сразу после запуска сервера.
WEB_OPEN_BROWSER = os.getenv("WEB_OPEN_BROWSER", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}

# Сколько постов VK максимум просматривать за один запуск.
VK_MAX_POSTS = int(os.getenv("VK_MAX_POSTS", "500"))


def ensure_data_dir() -> None:
    """Создаёт папку ``data/``, если её нет."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> dict[str, Any]:
    """Читает ``LAST_REQUEST_DATE`` из ``config/.env`` (граница новых постов VK)."""
    raw = os.environ.get(LAST_REQUEST_DATE_KEY, "0")
    try:
        return {"last_request_date": int(raw or 0)}
    except (TypeError, ValueError):
        return {"last_request_date": 0}


def set_env_value(key: str, value: str, comment: str = "") -> None:
    """Обновляет ``KEY=value`` в ``config/.env`` или добавляет в конец файла."""
    lines = ENV_FILE.read_text(encoding="utf-8-sig").splitlines() if ENV_FILE.is_file() else []
    prefix = f"{key}="
    for index, line in enumerate(lines):
        if line.strip().startswith(prefix):
            lines[index] = f"{key}={value}"
            break
    else:
        if lines and lines[-1].strip():
            lines.append("")
        if comment:
            lines.append(comment if comment.startswith("#") else f"# {comment}")
        lines.append(f"{key}={value}")

    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[key] = value


def save_config(settings: dict[str, Any]) -> None:
    """Сохраняет дату последнего запроса в ``config/.env`` как ``LAST_REQUEST_DATE``."""
    set_env_value(
        LAST_REQUEST_DATE_KEY,
        str(int(settings.get("last_request_date", 0) or 0)),
        "Дата последнего запроса к VK API (unix-секунды, обновляется автоматически)",
    )

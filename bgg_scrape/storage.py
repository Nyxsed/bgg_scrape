"""Чтение и запись JSON-файлов проекта (``data/*.json``).

Отдельный модуль нужен, чтобы и пайплайн, и веб-сервер работали с данными
одинаково и не зависели от текущей рабочей директории.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from bgg_scrape import config


def read_json(path: Path, default: Any) -> Any:
    """Читает JSON-файл; если файла нет или он битый — возвращает ``default``."""
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return default


def write_json(path: Path, data: Any) -> None:
    """Атомарно пишет JSON с отступами и без экранирования кириллицы."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_games(path: Path | None = None) -> list[dict]:
    """Вишлист BGG: список игр ``{id, name, ru_name, priority, wanttoplay}``."""
    games = read_json(path or config.BGG_FILE, [])
    return games if isinstance(games, list) else []


def save_games(games: list[dict], path: Path | None = None) -> None:
    write_json(path or config.BGG_FILE, games)


def load_matches(path: Path | None = None) -> list[dict]:
    """Совпадения постов барахолки с играми из вишлиста."""
    matches = read_json(path or config.MATCHES_FILE, [])
    return matches if isinstance(matches, list) else []


def save_matches(matches: list[dict], path: Path | None = None) -> None:
    write_json(path or config.MATCHES_FILE, matches)

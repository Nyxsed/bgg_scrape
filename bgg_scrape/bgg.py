"""Шаг 1: выгрузка вишлиста с BoardGameGeek.

Перед парсингом всегда очищает ``data/bgg_data.json`` и ``data/matches.json``.
Берёт коллекцию пользователя ``BGG_USERNAME`` и оставляет игры, которые
попали в вишлист с приоритетом 1/2/4 или отмечены «хочу сыграть».
Результат — ``data/bgg_data.json``.
"""

from __future__ import annotations

import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Позволяет запускать файл напрямую: python bgg_scrape/bgg.py
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bgg_scrape import config
from bgg_scrape.clean_data import clean as clean_data
from bgg_scrape.storage import save_games

COLLECTION_URL = "https://boardgamegeek.com/xmlapi/collection/{username}"
THING_URL = "https://boardgamegeek.com/xmlapi2/thing?id={game_id}"

# 1 — must have, 2 — love to have, 4 — thinking about it
WISHLIST_PRIORITIES = ("1", "2", "4")

REQUEST_TIMEOUT = 30
REQUEST_DELAY = 0.5  # пауза между запросами к BGG, чтобы не ловить 429/202
USER_AGENT = "bgg_scrape/1.0 (+https://github.com/Nyxsed/bgg_scrape)"

CYRILLIC = re.compile(r"[А-Яа-яЁё]")
# Украинские и белорусские буквы: такие альтернативные названия нам не нужны.
NON_RUSSIAN = re.compile(r"[ґєіїў]", re.IGNORECASE)


def _headers() -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/xml"}
    if config.BGG_TOKEN:
        headers["Authorization"] = f"Bearer {config.BGG_TOKEN}"
    return headers


def _build_session() -> requests.Session:
    """Сессия с ретраями: BGG периодически рвёт соединение или отдаёт 5xx/429."""
    retry = Retry(
        total=5,
        connect=5,
        read=5,
        status=5,
        backoff_factor=1,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        raise_on_status=False,
    )
    session = requests.Session()
    session.headers.update(_headers())
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


SESSION = _build_session()


def fetch_collection(username: str, retries: int = 5, delay: int = 3) -> list[dict]:
    """Скачивает коллекцию и возвращает игры, подходящие под фильтр вишлиста."""
    url = COLLECTION_URL.format(username=username)

    response = None
    for attempt in range(1, retries + 1):
        try:
            response = SESSION.get(url, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as exc:
            raise RuntimeError(f"Не удалось подключиться к BGG: {exc}") from exc
        if response.status_code == 200:
            break
        if response.status_code == 202:
            print(f"  Коллекция ещё обрабатывается на BGG, попытка {attempt}/{retries}…")
            time.sleep(delay)
            continue
        raise RuntimeError(
            f"BGG вернул HTTP {response.status_code} при загрузке коллекции {username!r}"
        )
    else:
        raise RuntimeError("BGG не отдал коллекцию за отведённое число попыток")

    try:
        root = ET.fromstring(response.text)
    except ET.ParseError as exc:
        raise RuntimeError(f"Не удалось разобрать XML от BGG: {exc}") from exc

    result: list[dict] = []
    for item in root.findall("item"):
        status = item.find("status")
        if status is None:
            continue

        priority = status.get("wishlistpriority")
        want_to_play = status.get("wanttoplay") == "1"
        if priority not in WISHLIST_PRIORITIES and not want_to_play:
            continue

        game_id = item.get("objectid")
        name_el = item.find("name")
        result.append(
            {
                "id": game_id,
                "name": name_el.text if name_el is not None else None,
                "ru_name": fetch_ru_name(game_id),
                "priority": priority,
                "wanttoplay": want_to_play,
            }
        )
        time.sleep(REQUEST_DELAY)

    return result


def fetch_ru_name(game_id: str) -> str | None:
    """Ищет русское название игры среди альтернативных имён на BGG."""
    try:
        response = SESSION.get(THING_URL.format(game_id=game_id), timeout=REQUEST_TIMEOUT)
    except requests.RequestException:
        # Один сбойный запрос не должен ронять весь вишлист.
        return None
    if response.status_code != 200:
        return None

    try:
        root = ET.fromstring(response.text)
    except ET.ParseError:
        return None

    for name in root.findall(".//name"):
        value = name.get("value")
        if not value or not CYRILLIC.search(value):
            continue
        # Отсекаем украинские/белорусские варианты, если буквы явно чужие.
        if not NON_RUSSIAN.search(value):
            return value
    return None


def main() -> int:
    """Точка входа шага: очищает старые данные, скачивает вишлист и пишет его."""
    clean_data()
    print(f"-> BGG: коллекция пользователя «{config.BGG_USERNAME}»")
    games = fetch_collection(config.BGG_USERNAME)
    save_games(games)

    with_ru = sum(1 for g in games if g.get("ru_name"))
    print(
        f"OK BGG: {len(games)} игр в вишлисте "
        f"(русские названия у {with_ru}) → {config.BGG_FILE.name}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 - верхний уровень: печатаем и выходим
        print(f"ОШИБКА BGG: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

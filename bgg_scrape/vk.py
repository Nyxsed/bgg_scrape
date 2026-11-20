"""Шаг 2: поиск постов VK-барахолки, в которых встречаются игры из вишлиста.

Читает ``data/bgg_data.json`` (его готовит ``bgg.py``), забирает новые посты
группы через VK API и дописывает совпадения в ``data/matches.json``.

Важно: файл ``matches.json`` не перезаписывается, а пополняется — история
совпадений сохраняется между запусками (дубли по ``post_id`` отсекаются).
"""

from __future__ import annotations

import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

# Позволяет запускать файл напрямую: python bgg_scrape/vk.py
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bgg_scrape import config
from bgg_scrape.storage import load_games, load_matches, save_matches

AUTH_URL = "https://oauth.vk.com/authorize"
TOKEN_URL = "https://oauth.vk.com/access_token"
REDIRECT_URI = "https://oauth.vk.com/blank.html"
SCOPE = "friends,photos,wall,fave,offline"
WALL_GET_URL = "https://api.vk.com/method/wall.get"

PAGE_SIZE = 50
REQUEST_TIMEOUT = 30
PAGE_DELAY = 0.34  # защита от rate limit VK (~3 запроса в секунду)


# --- Токен ---------------------------------------------------------------
def get_token() -> str:
    """Возвращает токен: из ``VK_ACCESS_TOKEN`` или через OAuth-вход в браузере."""
    if config.VK_ACCESS_TOKEN:
        print("  Использую готовый токен из VK_ACCESS_TOKEN")
        return config.VK_ACCESS_TOKEN

    if not config.VK_CLIENT_ID or not config.VK_CLIENT_SECRET:
        raise RuntimeError(
            "не заданы VK_CLIENT_ID и VK_CLIENT_SECRET — заполните .env (см. .env.example)"
        )

    print("1. Перейдите по ссылке в браузере и разрешите доступ:")
    print(
        f"{AUTH_URL}?client_id={config.VK_CLIENT_ID}"
        f"&scope={SCOPE}&response_type=code"
        f"&redirect_uri={REDIRECT_URI}&v={config.VK_API_VERSION}"
    )

    code = input("2. Вставьте code из адресной строки: ").strip()
    if not code:
        raise RuntimeError("code не введён — вход отменён")

    response = requests.get(
        TOKEN_URL,
        params={
            "client_id": config.VK_CLIENT_ID,
            "client_secret": config.VK_CLIENT_SECRET,
            "redirect_uri": REDIRECT_URI,
            "code": code,
        },
        timeout=REQUEST_TIMEOUT,
    )
    data = response.json()
    if "access_token" not in data:
        raise RuntimeError(f"VK не выдал токен: {data.get('error_description', data)}")
    return data["access_token"]


# --- Посты -----------------------------------------------------------------
def fetch_posts(
    token: str, last_date: int, max_count: int | None = None
) -> tuple[list[dict], bool]:
    """Забирает посты группы новее ``last_date`` (постранично, от новых к старым).

    Возвращает ``(посты, complete)``. ``complete=False`` означает, что упёрлись
    в лимит ``max_count`` и не дошли до постов старше ``last_date``: тогда
    границу в config.yaml двигать нельзя, иначе часть постов потеряется.
    """
    max_count = max_count or config.VK_MAX_POSTS
    posts: list[dict] = []
    offset = 0
    complete = False

    while True:
        response = requests.get(
            WALL_GET_URL,
            params={
                "owner_id": config.VK_OWNER_ID,
                "count": PAGE_SIZE,
                "offset": offset,
                "access_token": token,
                "v": config.VK_API_VERSION,
            },
            timeout=REQUEST_TIMEOUT,
        )
        data = response.json()

        if "error" in data:
            error = data["error"]
            raise RuntimeError(
                f"VK API вернул ошибку {error.get('error_code')}: {error.get('error_msg')}"
            )

        items = data.get("response", {}).get("items", [])
        if not items:
            complete = True
            break

        fresh = [p for p in items if p.get("date", 0) > last_date]
        posts.extend(fresh)

        # Посты идут от новых к старым: встретили старый — дальше смысла нет.
        if len(fresh) < len(items) or len(items) < PAGE_SIZE:
            complete = True
            break

        offset += PAGE_SIZE
        if offset >= max_count:
            print(
                f"  Достигнут лимит в {max_count} постов за запуск — "
                f"граница в config.yaml не сдвинута"
            )
            break

        time.sleep(PAGE_DELAY)

    return posts, complete


# --- Поиск совпадений ------------------------------------------------------
def _variant_hit(text: str, variant: str | None) -> bool:
    if not variant:
        return False
    pattern = r"\b" + re.escape(variant.lower()) + r"\b"
    return re.search(pattern, text) is not None


def find_matches(posts: list[dict], games: list[dict]) -> list[dict]:
    """Ищет игры из вишлиста в текстах постов.

    Название игры учитывается один раз, даже если в посте встречаются и
    русское, и английское название: в ``games`` попадает русское, если оно
    нашлось (оно понятнее в отчёте), иначе английское. ``game_ids`` нужен
    веб-отчёту, чтобы группировать совпадения по игре, а не по названию.
    """
    matches: list[dict] = []

    for post in posts:
        text = (post.get("text") or "").lower()
        if not text:
            continue

        game_names: list[str] = []
        game_ids: list[str] = []
        for game in games:
            hit = None
            for variant in (game.get("name"), game.get("ru_name")):
                if _variant_hit(text, variant):
                    hit = variant
            if hit is None:
                continue

            game_ids.append(str(game.get("id")))
            game_names.append(str(hit))

        if game_names:
            matches.append(
                {
                    "post_id": post["id"],
                    "date": post["date"],
                    "url": f"https://vk.com/wall{config.VK_OWNER_ID}_{post['id']}",
                    "text": post.get("text", ""),
                    "games": game_names,
                    "game_ids": game_ids,
                }
            )

    return matches


def merge_matches(old: list[dict], new: list[dict]) -> list[dict]:
    """Склеивает старые и новые совпадения, отдавая приоритет новым."""
    by_post: dict[int, dict] = {}
    for match in old + new:
        post_id = match.get("post_id")
        if post_id is not None:
            by_post[post_id] = match
    return sorted(by_post.values(), key=lambda m: m.get("date", 0), reverse=True)


def _format_date(timestamp: int) -> str:
    if not timestamp:
        return "начала времён"
    return datetime.fromtimestamp(timestamp).strftime("%d.%m.%Y %H:%M")


def main() -> int:
    """Точка входа шага: VK API → ``data/matches.json``."""
    games = load_games()
    if not games:
        raise RuntimeError(
            "нет вишлиста — сначала выполните шаг 1 (python -m bgg_scrape.bgg)"
        )

    token = get_token()
    settings = config.load_config()
    last_date = int(settings.get("last_request_date", 0) or 0)
    print(
        f"-> VK: посты группы {config.VK_OWNER_ID} "
        f"новее {_format_date(last_date)}"
    )

    posts, complete = fetch_posts(token, last_date)
    if not posts:
        print("OK VK: новых постов нет")
        return 0

    if complete:
        # Дату двигаем только после успешной загрузки, иначе потеряем посты.
        settings["last_request_date"] = max(p["date"] for p in posts)
        config.save_config(settings)
    else:
        print(
            "  Просмотрены не все посты: увеличьте VK_MAX_POSTS в .env, "
            "если нужен более глубокий проход"
        )

    found = find_matches(posts, games)
    merged = merge_matches(load_matches(), found)
    if found:
        save_matches(merged)

    print(
        f"OK VK: просмотрено {len(posts)} новых постов, "
        f"совпадений {len(found)}, всего в базе {len(merged)}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 - верхний уровень: печатаем и выходим
        print(f"ОШИБКА VK: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

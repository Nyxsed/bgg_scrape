"""Шаг 2: поиск постов VK-барахолки, в которых встречаются игры из вишлиста.

Читает ``data/bgg_data.json`` (его готовит ``bgg.py``), забирает новые посты
группы через VK API и дописывает совпадения в ``data/matches.json``.

Важно: файл ``matches.json`` не перезаписывается, а пополняется — история
совпадений сохраняется между запусками (дубли по ``post_id`` отсекаются).
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests

# Позволяет запускать файл напрямую: python bgg_scrape/vk.py
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bgg_scrape import config
from bgg_scrape.storage import load_games, load_matches, save_matches

AUTH_URL = "https://oauth.vk.com/authorize"
TOKEN_URL = "https://oauth.vk.com/access_token"
# redirect_uri в ссылке авторизации (классический blank.html).
REDIRECT_URI = "https://oauth.vk.com/blank.html"
# Браузер после авторизации VK уводит на oauth.vk.ru, и обмен кода принимает
# только тот redirect_uri, который реально был в ссылке. Поэтому при обмене
# сначала идёт redirect_uri из вставленной ссылки, затем эти варианты:
# .ru первым — VK сейчас канонизирует именно на него.
EXCHANGE_REDIRECT_URIS = (
    "https://oauth.vk.ru/blank.html",
    "https://oauth.vk.com/blank.html",
)
SCOPE = "friends,photos,wall,fave,offline"
WALL_GET_URL = "https://api.vk.com/method/wall.get"

PAGE_SIZE = 50
REQUEST_TIMEOUT = 30
PAGE_DELAY = 0.34  # защита от rate limit VK (~3 запроса в секунду)


# --- Токен ---------------------------------------------------------------
def _extract_param(raw: str, name: str) -> str | None:
    """Достаёт значение параметра из ссылки или строки вида ``code=...``."""
    match = re.search(rf"(?:^|[#?&]){name}=([^&#\s]+)", raw, re.IGNORECASE)
    return unquote(match.group(1)) if match else None


def _redirect_from_url(raw: str) -> str:
    """Собирает redirect_uri из ссылки, на которую VK вернул браузер."""
    parts = urlparse(raw)
    if not parts.scheme or not parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


def parse_auth_input(raw: str) -> dict[str, str]:
    """Разбирает ввод пользователя: токен, ссылку с code или сам code.

    Возвращает ``{"token": ...}`` либо ``{"code": ..., "redirect_uri": ...}``.
    """
    value = raw.strip().strip('"').strip("'")
    if not value:
        raise ValueError("пустой ввод — нужен токен или ссылка с code")

    token = _extract_param(value, "access_token")
    if token:
        return {"token": token}

    code = _extract_param(value, "code")
    if code:
        return {"code": code, "redirect_uri": _redirect_from_url(value)}

    # Одноразовый код VK — hex-строка.
    if re.fullmatch(r"[0-9a-fA-F]{8,}", value):
        return {"code": value, "redirect_uri": ""}

    # Готовый токен: длинная строка без пробелов (обычно начинается с vk1.).
    if " " not in value and "://" not in value and len(value) >= 20:
        return {"token": value}

    raise ValueError(
        "не похоже ни на токен, ни на ссылку с code. Подойдёт access_token, "
        "ссылка вида https://oauth.vk.ru/blank.html#code=... или сам code"
    )


def _explain_token_error(message: str) -> str:
    low = message.lower()
    if "redirect_uri" in low:
        return (
            "VK сравнивает redirect_uri при обмене кода с тем, что был в ссылке "
            "авторизации. Вставьте ссылку из адресной строки браузера целиком — "
            "из неё возьмётся правильный redirect_uri. Если приложение новое "
            "(VK ID), проверьте redirect_uri в настройках на dev.vk.com. "
            f"Ответ VK: {message}"
        )
    if "code" in low or "grant" in low:
        return (
            "Код авторизации одноразовый и живёт около 10 минут — получите новый "
            f"(ссылка авторизации печатается выше). Ответ VK: {message}"
        )
    return f"VK не выдал токен: {message}"


def _exchange_code(code: str, redirect_uri: str) -> str:
    """Меняет code на access_token, перебирая допустимые redirect_uri."""
    candidates: list[str] = []
    for uri in (redirect_uri, *EXCHANGE_REDIRECT_URIS):
        if uri and uri not in candidates:
            candidates.append(uri)

    last_error = ""
    for uri in candidates:
        response = requests.get(
            TOKEN_URL,
            params={
                "client_id": config.VK_CLIENT_ID,
                "client_secret": config.VK_CLIENT_SECRET,
                "redirect_uri": uri,
                "code": code,
            },
            timeout=REQUEST_TIMEOUT,
        )
        try:
            data = response.json()
        except ValueError:
            raise RuntimeError(f"VK вернул не JSON (HTTP {response.status_code})") from None

        if "access_token" in data:
            print(f"  Код обменян на токен (redirect_uri: {uri})")
            return data["access_token"]

        last_error = str(
            data.get("error_description") or data.get("error") or data
        )
        # Другая причина — перебор redirect_uri не поможет.
        if "redirect_uri" not in last_error.lower():
            break

    raise RuntimeError(_explain_token_error(last_error))


def save_token_to_env(token: str) -> None:
    """Сохраняет токен в ``config/.env``, чтобы не проходить OAuth каждый запуск."""
    path = config.ENV_FILE
    if not path.is_file():
        print("  config/.env не найден — токен не сохранён (задайте VK_ACCESS_TOKEN вручную)")
        return

    config.set_env_value("VK_ACCESS_TOKEN", token, "Токен, полученный через OAuth")
    print("  Токен сохранён в config/.env (VK_ACCESS_TOKEN)")


def _token_from(raw_credentials: str, source: str) -> str:
    parsed = parse_auth_input(raw_credentials)

    if "token" in parsed:
        if source != "env":
            save_token_to_env(parsed["token"])
        return parsed["token"]

    if not config.VK_CLIENT_ID or not config.VK_CLIENT_SECRET:
        raise RuntimeError(
            "не задан VK_SERVICE_TOKEN (или VK_ACCESS_TOKEN / VK_CLIENT_ID + "
            "VK_CLIENT_SECRET для OAuth) — заполните config/.env "
            "(см. config/.env.example)"
        )

    token = _exchange_code(parsed["code"], parsed["redirect_uri"])
    save_token_to_env(token)
    return token


def get_token(raw_credentials: str | None = None) -> str:
    """Возвращает токен VK.

    Порядок: аргумент ``--auth`` → ``VK_ACCESS_TOKEN`` → ``VK_SERVICE_TOKEN`` →
    интерактивный ввод. В любом месте принимается и токен, и ссылка с code,
    и сам code.
    """
    if raw_credentials:
        return _token_from(raw_credentials, "arg")

    if config.VK_ACCESS_TOKEN:
        print("  Использую готовый токен из VK_ACCESS_TOKEN")
        return config.VK_ACCESS_TOKEN

    if config.VK_SERVICE_TOKEN:
        print("  Использую сервисный ключ из VK_SERVICE_TOKEN")
        return config.VK_SERVICE_TOKEN

    if not config.VK_CLIENT_ID or not config.VK_CLIENT_SECRET:
        raise RuntimeError(
            "не задан VK_SERVICE_TOKEN (или VK_ACCESS_TOKEN / VK_CLIENT_ID + "
            "VK_CLIENT_SECRET для OAuth) — заполните config/.env "
            "(см. config/.env.example)"
        )

    print("1. Откройте ссылку в браузере и разрешите доступ:")
    print(
        f"{AUTH_URL}?client_id={config.VK_CLIENT_ID}"
        f"&scope={SCOPE}&response_type=code"
        f"&redirect_uri={REDIRECT_URI}&v={config.VK_API_VERSION}"
    )
    print("   После разрешения доступа браузер откроет пустую страницу —")
    print("   скопируйте её адрес целиком (в нём есть #code=...) или готовый токен.")

    if not sys.stdin.isatty():
        raise RuntimeError(
            "нет интерактивного ввода: положите VK_ACCESS_TOKEN в config/.env "
            "или передайте токен/ссылку через --auth"
        )

    raw = input("2. Вставьте токен или ссылку с code из адресной строки: ")
    return _token_from(raw, "prompt")


# --- Посты -----------------------------------------------------------------
def fetch_posts(
    token: str, last_date: int, max_count: int | None = None
) -> tuple[list[dict], bool]:
    """Забирает посты группы новее ``last_date`` (постранично, от новых к старым).

    Возвращает ``(посты, complete)``. ``complete=False`` означает, что упёрлись
    в лимит ``max_count`` и не дошли до постов старше ``last_date``.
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

        # Посты идут от новых к старым — сразу пропускаем старые
        for p in items:
            if p.get("date", 0) <= last_date:
                # Нашли пост не новее last_request_date — вся страница устарела
                complete = True
                break
            posts.append(p)

        # Если дошли до конца страницы или нашли старый пост
        if len(items) < PAGE_SIZE or any(p.get("date", 0) <= last_date for p in items):
            complete = True
            break

        offset += PAGE_SIZE
        if offset >= max_count:
            print(
                f"  Достигнут лимит в {max_count} постов за запуск — "
                f"просмотрены не все новые посты"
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


def _save_request_time(settings: dict) -> None:
    """Отмечает в config/.env время последнего успешного парсинга."""
    settings["last_request_date"] = int(time.time())
    config.save_config(settings)


def main(argv: list[str] | None = None) -> int:
    """Точка входа шага: VK API → ``data/matches.json``."""
    parser = argparse.ArgumentParser(
        description="Поиск постов VK-барахолки с играми из вишлиста"
    )
    parser.add_argument(
        "--auth",
        help="токен VK, ссылка с code или сам code (иначе спросит интерактивно)",
    )
    args = parser.parse_args(argv)

    games = load_games()
    if not games:
        raise RuntimeError(
            "нет вишлиста — сначала выполните шаг 1 (python -m bgg_scrape.bgg)"
        )

    token = get_token(args.auth)
    settings = config.load_config()
    last_date = int(settings.get("last_request_date", 0) or 0)
    print(
        f"-> VK: посты группы {config.VK_OWNER_ID} "
        f"новее {_format_date(last_date)}"
    )

    posts, complete = fetch_posts(token, last_date)
    if not posts:
        _save_request_time(settings)
        print("OK VK: новых постов нет")
        return 0

    found = find_matches(posts, games)
    merged = merge_matches(load_matches(), found)
    if found:
        save_matches(merged)

    print(
        f"OK VK: просмотрено {len(posts)} новых постов, "
        f"совпадений {len(found)}, всего в базе {len(merged)}"
    )

    # last_request_date — время последнего запроса, а не дата последнего поста,
    # поэтому обновляем его после парсинга независимо от полноты прохода.
    _save_request_time(settings)
    if not complete:
        print(
            "  Просмотрены не все посты: увеличьте VK_MAX_POSTS в config/.env "
            "для более глубокого прохода"
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 - верхний уровень: печатаем и выходим
        print(f"ОШИБКА VK: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

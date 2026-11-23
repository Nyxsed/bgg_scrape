"""Шаг 3: веб-отчёт по данным ``data/matches.json``.

Поднимает локальный Flask-сервер с одной страницей: все совпадения постов
барахолки с играми из вишлиста, фильтры, поиск и сводка по вишлисту.

Запуск отдельно::

    python -m bgg_scrape.web.server --port 8000

Или через общий ``run.py`` (он поднимает сервер после шагов BGG и VK).
"""

from __future__ import annotations

import argparse
import os
import re
import socket
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from markupsafe import Markup, escape

# Позволяет запускать файл напрямую: python bgg_scrape/web/server.py
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bgg_scrape import config
from bgg_scrape.storage import load_games, load_matches

BUY_RE = re.compile(r"куплю|ищу|разыскива|хочу купить|купля", re.IGNORECASE)
SELL_RE = re.compile(
    r"продам|продаю|продаётся|продается|обменяю|меняю|на продажу", re.IGNORECASE
)

PRIORITY_LABELS = {
    "1": "must have",
    "2": "love to have",
    "4": "смотрю",
}

INTENT_LABELS = {
    "buy": "куплю",
    "mixed": "купля / продажа",
}


def detect_intent(text: str) -> str:
    """Грубая оценка намерения поста: покупка, продажа или смешанный."""
    buy = BUY_RE.search(text) is not None
    sell = SELL_RE.search(text) is not None
    if buy and sell:
        return "mixed"
    if buy:
        return "buy"
    if sell:
        return "sell"
    return ""


def highlight(text: str, games: list[str]) -> Markup:
    """Экранирует текст поста и подсвечивает найденные названия игр."""
    safe = str(escape(text))
    names = sorted({g for g in games if g}, key=len, reverse=True)
    for name in names:
        pattern = re.compile(re.escape(str(escape(name))), re.IGNORECASE)
        safe = pattern.sub(lambda m: f"<mark>{m.group(0)}</mark>", safe)
    return Markup(safe)


def ru_plural(number: int, one: str, few: str, many: str) -> str:
    """Русское склонение: 1 совпадение, 2 совпадения, 5 совпадений."""
    n = abs(int(number)) % 100
    n1 = n % 10
    if 11 <= n <= 14:
        return many
    if n1 == 1:
        return one
    if 2 <= n1 <= 4:
        return few
    return many


def _format_dt(timestamp: int | None) -> str:
    if not timestamp:
        return "—"
    return datetime.fromtimestamp(int(timestamp)).strftime("%d.%m.%Y %H:%M")


def _build_view() -> dict:
    """Готовит данные для шаблона: карточки, статистику и вишлист."""
    games = load_games()
    raw_matches = load_matches()

    games_by_id = {str(g.get("id")): g for g in games}
    name_to_id = {}
    for game in games:
        for key in ("name", "ru_name"):
            value = game.get(key)
            if value:
                name_to_id[value.lower()] = str(game.get("id"))

    post_counts: dict[str, int] = {}
    matches = []
    for match in raw_matches:
        text = match.get("text") or ""
        game_names = [str(g) for g in match.get("games") or [] if g]

        # Новые записи содержат game_ids, старые — только названия.
        ids: list[str] = []
        for raw_id in match.get("game_ids") or []:
            if raw_id is not None:
                ids.append(str(raw_id))
        if not ids:
            for name in game_names:
                game_id = name_to_id.get(name.lower())
                if game_id:
                    ids.append(game_id)
        ids = list(dict.fromkeys(ids))

        for game_id in ids:
            post_counts[game_id] = post_counts.get(game_id, 0) + 1

        matches.append(
            {
                "post_id": match.get("post_id"),
                "date": match.get("date") or 0,
                "url": match.get("url") or "",
                "text": text,
                "games": game_names,
                "game_ids": ids,
                "intent": detect_intent(text),
                "search": " ".join([text, *game_names, str(match.get("url") or "")]).lower(),
            }
        )

    matched_games = []
    for game in games:
        game_id = str(game.get("id"))
        count = post_counts.get(game_id, 0)
        matched_games.append(
            {
                "id": game_id,
                "name": game.get("name") or "",
                "ru_name": game.get("ru_name") or "",
                "priority": PRIORITY_LABELS.get(str(game.get("priority")), ""),
                "wanttoplay": bool(game.get("wanttoplay")),
                "count": count,
            }
        )
    matched_games.sort(key=lambda g: (-g["count"], g["name"].lower()))

    dates = [m["date"] for m in matches if m["date"]]
    updated_at = None
    if config.MATCHES_FILE.is_file():
        updated_at = datetime.fromtimestamp(config.MATCHES_FILE.stat().st_mtime)

    matched_ids = [g for g in matched_games if g["count"] > 0]
    return {
        "matches": matches,
        "wishlist": matched_games,
        "stats": {
            "matches": len(matches),
            "games_matched": len(matched_ids),
            "wishlist_total": len(matched_games),
            "buy": sum(1 for m in matches if m["intent"] in ("buy", "mixed")),
            "from": _format_dt(min(dates)) if dates else "—",
            "to": _format_dt(max(dates)) if dates else "—",
            "updated": updated_at.strftime("%d.%m.%Y %H:%M") if updated_at else "—",
        },
        "intent_labels": INTENT_LABELS,
    }


def create_app() -> Flask:
    """Создаёт Flask-приложение (фабрика — удобно и для тестов, и для run.py)."""
    app = Flask(__name__)
    app.config["JSON_AS_ASCII"] = False
    app.json.ensure_ascii = False

    app.jinja_env.filters["highlight"] = highlight
    app.jinja_env.filters["plural"] = ru_plural
    app.jinja_env.filters["dt"] = _format_dt

    @app.get("/")
    def index():
        return render_template("index.html", **_build_view())

    @app.get("/api/matches")
    def api_matches():
        return jsonify(load_matches())

    @app.get("/api/wishlist")
    def api_wishlist():
        return jsonify(_build_view()["wishlist"])

    @app.after_request
    def no_cache(response):
        # Данные меняются при каждом запуске пайплайна — кеш только мешает.
        if request.path in {"/", "/api/matches", "/api/wishlist"}:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("404.html"), 404

    return app


def _open_browser_when_ready(host: str, port: int, url: str) -> None:
    """Открывает отчёт в браузере, когда сервер уже слушает порт."""
    connect_host = "127.0.0.1" if host in {"", "0.0.0.0", "::"} else host

    def open_page() -> None:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with socket.create_connection((connect_host, port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            print(
                "  Не удалось дождаться сервера — откройте страницу вручную",
                file=sys.stderr,
            )
            return
        try:
            webbrowser.open(url)
        except Exception as exc:  # noqa: BLE001 - браузер может быть не настроен
            print(f"  Не удалось открыть браузер: {exc}", file=sys.stderr)

    threading.Thread(target=open_page, daemon=True).start()


def serve(host: str | None = None, port: int | None = None, debug: bool = False) -> None:
    """Поднимает сервер и блокирует поток до Ctrl+C."""
    host = host or config.WEB_HOST
    port = port or config.WEB_PORT
    browser_host = "127.0.0.1" if host in {"", "0.0.0.0", "::"} else host
    url = f"http://{browser_host}:{port}/"
    print(f"-> Веб-отчёт: {url}  (Ctrl+C — остановить)")
    if not config.MATCHES_FILE.is_file():
        print("  Внимание: data/matches.json ещё нет, страница будет пустой")
    # При debug=True Flask перезапускает процесс: открываем страницу только
    # из дочернего процесса, который действительно слушает порт.
    if config.WEB_OPEN_BROWSER and (
        not debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true"
    ):
        _open_browser_when_ready(host, port, url)
    app = create_app()
    app.run(host=host, port=port, debug=debug, use_reloader=debug)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Веб-отчёт по совпадениям VK-барахолки с вишлистом BGG"
    )
    parser.add_argument("--host", default=config.WEB_HOST, help="хост (по умолчанию 127.0.0.1)")
    parser.add_argument("--port", type=int, default=config.WEB_PORT, help="порт (по умолчанию 8000)")
    parser.add_argument("--debug", action="store_true", help="режим отладки Flask")
    args = parser.parse_args(argv)

    serve(host=args.host, port=args.port, debug=args.debug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

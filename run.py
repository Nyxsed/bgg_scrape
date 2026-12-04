#!/usr/bin/env python3
"""Единственный скрипт запуска проекта.

Порядок работы:

1. ``bgg_scrape.bgg``  — очищает ``data/bgg_data.json`` и ``data/matches.json``,
   затем выгружает вишлист с BoardGameGeek в ``data/bgg_data.json``;
2. ``bgg_scrape.vk``   — ищет новые посты барахолки с играми из вишлиста
   и дописывает совпадения в ``data/matches.json``;
3. ``bgg_scrape.web.server`` — поднимает локальный веб-отчёт по совпадениям.

Примеры::

    python run.py                      # полный цикл + веб-отчёт
    python run.py --no-web             # только собрать данные
    python run.py --no-bgg --no-vk     # только открыть отчёт по старым данным
    python run.py --no-bgg             # обновить барахолку и открыть отчёт
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bgg_scrape import bgg, config, vk
from bgg_scrape.storage import load_matches
from bgg_scrape.web import server

TOTAL_STEPS = 3


def _step(number: int, title: str) -> None:
    print("\n" + "=" * 72)
    print(f"Шаг {number}/{TOTAL_STEPS}. {title}")
    print("=" * 72)


def _run_step(number: int, title: str, action) -> bool:
    """Выполняет шаг пайплайна; возвращает False, если шаг упал."""
    _step(number, title)
    started = time.perf_counter()
    try:
        action()
    except KeyboardInterrupt:
        raise
    except Exception as exc:  # noqa: BLE001 - хотим понятное сообщение, а не стек
        print(f"\nОШИБКА на шаге {number}: {exc}", file=sys.stderr)
        return False
    print(f"  ({time.perf_counter() - started:.1f} c)")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="BGG-вишлист × VK-барахолка: сбор данных и веб-отчёт",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--no-bgg", action="store_true", help="не обновлять вишлист BGG")
    parser.add_argument("--no-vk", action="store_true", help="не опрашивать VK API")
    parser.add_argument("--no-web", action="store_true", help="не запускать веб-сервер")
    parser.add_argument("--host", default=config.WEB_HOST, help="хост веб-отчёта")
    parser.add_argument("--port", type=int, default=config.WEB_PORT, help="порт веб-отчёта")
    parser.add_argument("--debug", action="store_true", help="отладка Flask")
    parser.add_argument(
        "--vk-auth",
        help="токен VK, ссылка с code или сам code (иначе спросит у VK интерактивно)",
    )
    args = parser.parse_args(argv)

    print("=" * 72)
    print("  BGG wishlist × VK барахолка")
    print("=" * 72)

    if args.no_bgg and args.no_vk and args.no_web:
        parser.error("все шаги отключены — нечего делать")

    if not args.no_bgg:
        if not _run_step(1, "Очистка данных + вишлист BGG", bgg.main):
            print(
                "\nПодсказка: веб-отчёт по уже собранным данным — "
                "python run.py --no-bgg --no-vk",
                file=sys.stderr,
            )
            return 1

    if not args.no_vk:
        vk_argv = ["--auth", args.vk_auth] if args.vk_auth else []
        if not _run_step(2, "Поиск совпадений на VK-барахолке", lambda: vk.main(vk_argv)):
            print(
                "\nПодсказка: веб-отчёт по уже собранным данным — "
                "python run.py --no-bgg --no-vk",
                file=sys.stderr,
            )
            return 1

    matches = load_matches()
    print(f"\nИтого в data/matches.json: {len(matches)} совпадений")

    if args.no_web:
        return 0

    _step(3, "Веб-отчёт по совпадениям")
    try:
        server.serve(host=args.host, port=args.port, debug=args.debug)
    except KeyboardInterrupt:
        print("\nСервер остановлен")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130) from None

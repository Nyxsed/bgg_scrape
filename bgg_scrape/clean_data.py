"""Очистка данных перед запуском парсинга.

Удаляет старые совпадения и данные из BGG, чтобы начать с чистого листа.
Выполняется через: python -m bgg_scrape.clean_data
"""

from bgg_scrape import config


def clean() -> None:
    """Удаляет bgg_data.json и matches.json, если они существуют."""
    print("Очистка файлов данных...")

    for path in (config.MATCHES_FILE, config.BGG_FILE):
        if path.is_file():
            print(f"Удаляю {path.name}...")
            path.unlink()

    print("Очистка завершена!")


def main() -> None:
    """Точка входа: очищает файлы и подсказывает следующие шаги."""
    clean()
    print("\nТеперь выполните:")
    print("  python -m bgg_scrape.bgg   # Загрузить игры из BGG")
    print("  python -m bgg_scrape.vk   # Парсить VK")


if __name__ == "__main__":
    main()

import requests
import xml.etree.ElementTree as ET
import json
import time
import re
from pathlib import Path

TOKEN = "REDACTED"

headers = {
    "Authorization": f"Bearer {TOKEN}"
}


def fetch_bgg_collection(username: str, retries: int = 5, delay: int = 3):
    url = f"https://boardgamegeek.com/xmlapi/collection/{username}"

    for attempt in range(retries):
        response = requests.get(url, headers=headers)
        
        if response.status_code == 200:
            break
        elif response.status_code == 202:
            print(f"Коллекция в обработке, попытка {attempt+1}/{retries}...")
            time.sleep(delay)
        else:
            raise Exception(f"Ошибка загрузки: {response.status_code}")
    else:
        raise Exception("Не удалось получить коллекцию после нескольких попыток")

    root = ET.fromstring(response.text)
    result = []

    for item in root.findall("item"):
        game_id = item.get("objectid")
        base_name = item.find("name").text if item.find("name") is not None else None

        status = item.find("status")
        if status is None:
            continue

        priority = status.get("wishlistpriority")
        wanttoplay = status.get("wanttoplay")

        if priority in ("1", "2", "4") or wanttoplay == "1":
            ru_name = fetch_ru_name(game_id)
            result.append({
                "id": game_id,
                "name": base_name,
                "ru_name": ru_name,
                "priority": priority,
                "wanttoplay": wanttoplay == "1"
            })

    return result


def fetch_ru_name(game_id: str):
    """Запрашивает альтернативные имена игры и ищет именно русское название"""
    url = f"https://boardgamegeek.com/xmlapi2/thing?id={game_id}"
    response = requests.get(url, headers=headers)
    if response.status_code != 200:
        return None

    root = ET.fromstring(response.text)
    for name in root.findall(".//name"):
        value = name.get("value")
        if not value:
            continue
        # Проверка на кириллицу
        if re.search(r"[А-Яа-яЁё]", value):
            # Исключаем украинский/белорусский
            if not re.search(r"[ґєіїў]", value, re.IGNORECASE):
                return value  # первое подходящее название
    return None


if __name__ == "__main__":
    username = "simakover"  # подставьте свой BGG-логин
    games = fetch_bgg_collection(username)

    out_file = Path("bgg_data.json")
    out_file.write_text(json.dumps(games, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Сохранено {len(games)} игр в {out_file}")

import requests
import json
import time
import re
import yaml
from pathlib import Path

# --- Настройки VK ---
CLIENT_ID = "7867126"
CLIENT_SECRET = "REDACTED"
REDIRECT_URI = "https://oauth.vk.com/blank.html"
API_VERSION = "5.131"
OWNER_ID = -114967596  # группа барахолки

# --- Файлы ---
CONFIG_FILE = Path("config.yaml")
BGG_FILE = Path("bgg_data.json")
RESULT_FILE = Path("matches.json")


# --- Работа с YAML ---
def load_config():
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {"last_request_date": 0}


def save_config(config):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        yaml.safe_dump(config, f, allow_unicode=True, sort_keys=False)


# --- Получение токена ---
def get_token():
    print("1. Перейди по ссылке в браузере и разреши доступ:")
    url = (
        f"https://oauth.vk.com/authorize?"
        f"client_id={CLIENT_ID}"
        f"&scope=friends,photos,wall,fave,offline"
        f"&response_type=code"
        f"&redirect_uri={REDIRECT_URI}"
        f"&v={API_VERSION}"
    )
    print(url)

    code = input("2. Вставь сюда code из адресной строки: ").strip()

    resp = requests.get(
        "https://oauth.vk.com/access_token",
        params={
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "redirect_uri": REDIRECT_URI,
            "code": code,
        },
    )
    data = resp.json()
    if "access_token" not in data:
        raise Exception(f"Ошибка получения токена: {data}")

    return data["access_token"]


# --- Загрузка игр BGG ---
def load_games():
    return json.loads(BGG_FILE.read_text(encoding="utf-8"))


# --- Получение постов VK с постраничной загрузкой ---
def fetch_posts(token, last_date, max_count=500):
    url = "https://api.vk.com/method/wall.get"
    all_posts = []
    offset = 0    
    while True:
        params = {
            "owner_id": OWNER_ID,
            "count": 50,
            "offset": offset,
            "access_token": token,
            "v": API_VERSION
        }
        resp = requests.get(url, params=params)
        data = resp.json()
                
        if "error" in data:
            raise Exception(f"Ошибка VK API: {data['error']}")

        items = data["response"]["items"]
        if not items:
            break
                
        # фильтруем по дате
        new_posts = [p for p in items if p["date"] > last_date]
        all_posts.extend(new_posts)

        # если встретили старые посты — дальше не идём
        if any(p["date"] <= last_date for p in items):
            break

        offset += 50
        if offset >= max_count:
            break

        time.sleep(0.34)  # защита от rate limit

    return all_posts


# --- Поиск совпадений с играми ---
def find_matches(posts, games):
    matches = []

    for post in posts:        
        text = post.get("text", "").lower()
        found_games = []
        for g in games:
            candidates = {g["name"].lower()} if g.get("name") else set()
            if g.get("ru_name"):
                candidates.add(g["ru_name"].lower())
            for c in candidates:
                if not c:
                    continue
                pattern = r"\b" + re.escape(c) + r"\b"
                if re.search(pattern, text):
                    found_games.append(c)
        if found_games:
            matches.append({
                "post_id": post["id"],
                "date": post["date"],
                "url": f"https://vk.com/wall{OWNER_ID}_{post['id']}",
                "text": post["text"],
                "games": found_games
            })
    return matches


# --- Основная логика ---
def main():
    token = get_token()  # каждый раз новый токен
    config = load_config()
    last_date = config.get("last_request_date", 0)

    games = load_games()
    posts = fetch_posts(token, last_date)

    # обновляем дату последнего запроса
    max_date = max(p["date"] for p in posts)
    config["last_request_date"] = max_date
    save_config(config)

    if not posts:
        print("Новых постов нет")
        return

    matches = find_matches(posts, games)

    if matches:
        RESULT_FILE.write_text(json.dumps(matches, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Найдено {len(matches)} совпадений, сохранено в {RESULT_FILE}")
    else:
        print("Совпадений не найдено")

if __name__ == "__main__":
    main()

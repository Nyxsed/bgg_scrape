# bgg_scrape — вишлист BGG × барахолка VK

Собирает вишлист с BoardGameGeek, ищет эти игры в постах VK-группы с
настольными играми и показывает результат на локальной веб-странице.

Пайплайн из трёх шагов, в корне — один скрипт запуска:

1. **BGG** — коллекция пользователя → игры из вишлиста (приоритеты 1/2/4 или
   «хочу сыграть») + русские названия → `data/bgg_data.json`;
2. **VK** — новые посты группы через `wall.get`, поиск названий в текстах →
   `data/matches.json`;
3. **Веб-отчёт** — локальный Flask-сервер со страницей результатов по
   `matches.json`.

## Структура проекта

```
run.py                     # единственная точка входа: BGG → VK → веб-отчёт
config.yaml                # дата последнего запроса к VK API
requirements.txt
.env.example               # шаблон секретов (копируется в .env)
.gitignore

bgg_scrape/
    __init__.py
    config.py              # пути, .env, config.yaml
    storage.py             # чтение/запись data/*.json
    bgg.py                 # шаг 1: вишлист BGG
    vk.py                  # шаг 2: посты VK + поиск совпадений
    web/
        server.py          # шаг 3: Flask-сервер отчёта
        templates/         # index.html, 404.html
        static/style.css

data/
    bgg_data.json          # вишлист (генерируется)
    matches.json           # совпадения (генерируется, пополняется)

docs/
    recommendations.md     # разбор данных и рекомендации по анализу группы
```

## Установка

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Настройка

```powershell
Copy-Item .env.example .env
```

Заполнить `.env`:

| Переменная | Что это |
|---|---|
| `BGG_USERNAME` | логин на BoardGameGeek |
| `BGG_TOKEN` | API-токен BGG (профиль → API token) |
| `VK_CLIENT_ID` | id приложения VK (по умолчанию уже указан) |
| `VK_CLIENT_SECRET` | секрет приложения VK (dev.vk.com) |
| `VK_OWNER_ID` | id группы-барахолки, отрицательный |
| `VK_ACCESS_TOKEN` | необязательно: готовый токен, чтобы не проходить OAuth |
| `VK_MAX_POSTS` | лимит постов за один запуск (по умолчанию 500) |
| `WEB_HOST`, `WEB_PORT` | адрес веб-отчёта (по умолчанию 127.0.0.1:8000) |

Секреты хранятся только в `.env`, в git он не попадает.

## Запуск

```powershell
python run.py                       # всё: BGG → VK → веб-отчёт
python run.py --no-web              # только обновить данные
python run.py --no-bgg --no-vk      # только открыть отчёт по старым данным
python run.py --no-bgg              # обновить VK и открыть отчёт
python run.py --port 8080           # другой порт
```

Отчёт открывается на <http://127.0.0.1:8000/>.

Отдельные шаги, если нужно:

```powershell
python -m bgg_scrape.bgg
python -m bgg_scrape.vk
python -m bgg_scrape.web.server --port 8000
```

При первом запуске `vk.py` попросит пройти OAuth: открыть ссылку, разрешить
доступ и вставить `code` из адресной строки. Чтобы не повторять это каждый раз,
положите полученный `access_token` в `.env` как `VK_ACCESS_TOKEN`.

## Веб-отчёт

![Страница отчёта](docs/screenshot.png)

Что есть на странице:

- поиск по тексту поста, названию игры и ссылке;
- фильтр по конкретной игре и сортировка по дате;
- подсветка найденных названий и галочка «скрыть «куплю»»;
- сводка: сколько всего совпадений, сколько игр вишлиста уже встречалось;
- таблица вишлиста с числом постов по каждой игре;
- JSON для внешних скриптов: `/api/matches` и `/api/wishlist`.

## Дата последнего запроса

`config.yaml`:

```yaml
last_request_date: 1780254000
```

Это unix-время в секундах — граница, начиная с которой VK отдаёт новые посты.
`1780254000` = 01.06.2026 00:00 по Екатеринбургу (UTC+5). Пересчитать для другой
даты:

```powershell
python -c "from datetime import datetime, timezone, timedelta; print(int(datetime(2026, 6, 1, tzinfo=timezone(timedelta(hours=5))).timestamp()))"
```

Пайплайн сам двигает границу после успешного прохода. Если упирается в
`VK_MAX_POSTS` и не доходит до старых постов — граница не сдвигается, чтобы
ничего не потерять.

## Как устроен поиск

- сравниваются английское и русское названия игры, регистр не важен,
  учитываются границы слов;
- одна игра учитывается один раз, даже если в посте есть оба названия;
- `matches.json` не перезаписывается, а пополняется: дубли по `post_id`
  отсекаются, история сохраняется между запусками;
- `data/*.json` можно удалить — при следующем запуске файлы создадутся заново.

## Безопасность и публикация на GitHub

- В коде секретов нет: только `.env` (в `.gitignore`).
- ⚠️ В первом коммите (`Initial commit`) токены BGG/VK ещё лежали прямо в
  `bgg.py` и `vk.py`. Перед публикацией перевыпустите токены и либо очистите
  историю, либо публикуйте только свежую историю:

```powershell
git checkout --orphan clean-main
git add -A
git commit -m "bgg_scrape: вишлист BGG и поиск игр на VK-барахолке"
git branch -D main
git branch -m main
git remote add origin https://github.com/<user>/bgg_scrape.git
git push -u origin main
```

## Рекомендации по анализу группы

Разбор текущих данных, слабых мест поиска и того, что стоит мониторить:
[docs/recommendations.md](docs/recommendations.md).

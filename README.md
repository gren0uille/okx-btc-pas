# okx-btc-pas

Прогноз объёма торгов и волатильности BTC/USDT на бирже OKX на следующие
сутки. Постановка задачи: [docs/01_problem_statement.md](docs/01_problem_statement.md).

## Запуск

Нужен Docker Desktop.

```bash
cp .env.example .env      # задать пароли и ключ
docker compose up -d
```

Первый запуск загружает историю с 2018 года, это занимает около минуты.
Superset открывается на http://localhost:8088, логин и пароль заданы в `.env`.
Дальше конвейер запускается сам каждый день в 00:30 UTC.

## Архитектура

![Архитектура](docs/architecture.png)

Исходник схемы для draw.io: `docs/architecture.drawio`.

| Слой | Что хранит |
|---|---|
| raw | данные источников как есть, значения текстом |
| clean | проверенные данные в числах, плохие строки уходят в журнал качества |
| mart | витрина признаков и целей, метрики моделей, прогнозы |
| hist | версии значений, которые источник исправил задним числом (SCD Type 2) |
| meta | журналы, справочник источников, каталог таблиц, происхождение показателей |

## Код: шаги по порядку

| Файл | Что делает |
|---|---|
| `sources.py` | скачивает данные четырёх источников |
| `step1_load.py` | сохраняет новые даты в raw, пишет журнал загрузок |
| `step2_clean.py` | проверяет каждую строку, хорошие переносит в clean |
| `step3_mart.py` | строит витрину: признаки суток d, цели суток d+1 |
| `step4_quality.py` | проверяет таблицы целиком, при критичной ошибке прогноз не строится |
| `step5_model.py` | обучает три модели, выбирает лучшую, строит прогноз на завтра |
| `step6_metadata.py` | справочник, каталог, происхождение, представления для Superset |
| `pipeline.py` | запускает шаги 1–6 по порядку, по расписанию |
| `schema.sql`, `views.sql` | все таблицы и представления обычным SQL |
| `superset/dashboards/` | два дашборда в YAML, импортируются при старте |

Файлы Python и SQL лежат в `src/okx_btc_pas/`.

## Стек

Python 3.13, PostgreSQL 16, pandas, scikit-learn, Apache Superset 4.1,
Docker Compose. Настройки задаются в `.env`.

## Команды

```bash
# запуск конвейера вручную
docker compose run --rm pipeline python -m okx_btc_pas.pipeline

# путь показателя от источника до дашборда на дату
docker compose run --rm pipeline python -m okx_btc_pas.step6_metadata volume 2026-09-18

# после правки YAML дашбордов: пересоздать служебную базу Superset
docker compose rm -sf superset
docker volume rm okx-btc-pas_superset_data
docker compose up -d --build superset

# тесты (база SQLite в памяти, источники подменены)
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

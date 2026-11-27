# шаг 6: справочник источников, каталог таблиц, происхождение,
# представления Superset
# путь показателя на дату:
#   python -m okx_btc_pas.step6_metadata volume 2026-09-18

import os
import sys
from datetime import date, timedelta
from pathlib import Path

from .db import connect, create_tables, read_table, read_value, run_sql

VIEWS_FILE = Path(__file__).parent / "views.sql"

# этапы цепочки происхождения из методических указаний
STAGES = ["Источник", "Загрузка", "Преобразование", "Слой хранения",
          "Витрина", "Показатель", "Дашборд"]

# справочник: код в системе, название, формат, код у источника, таблица raw
SOURCES = [
    ("okx", "OKX: свечи BTC/USDT", "JSON", "BTC-USDT, бар 1Dutc",
     "raw.okx_candles"),
    ("cbr", "Банк России: курс доллара", "XML", "R01235", "raw.cbr_usd_rub"),
    ("fear_greed", "Индекс страха и жадности", "JSON", "fng",
     "raw.fear_greed"),
    ("fed_rate", "FRED: ставка ФРС", "CSV", "DFF", "raw.fed_rate"),
]

# (таблица, слой, чем заполняется, описание)
DATASETS = [
    ("raw.okx_candles", "raw", "step1_load",
     "Свечи BTC/USDT за сутки, текст как в ответе OKX"),
    ("raw.cbr_usd_rub", "raw", "step1_load",
     "Курс доллара Банка России, текст как в XML"),
    ("raw.fear_greed", "raw", "step1_load",
     "Индекс страха и жадности alternative.me"),
    ("raw.fed_rate", "raw", "step1_load", "Ставка ФРС из FRED (ряд DFF)"),
    ("hist.factor_versions", "hist", "step1_load",
     "Версии значений индекса и ставки ФРС (SCD Type 2)"),
    ("clean.okx_candles", "clean", "step2_clean",
     "Свечи, прошедшие проверки, в числах"),
    ("clean.cbr_usd_rub", "clean", "step2_clean", "Курс за 1 доллар"),
    ("clean.fear_greed", "clean", "step2_clean", "Индекс 0–100"),
    ("clean.fed_rate", "clean", "step2_clean", "Ставка ФРС, % годовых"),
    ("mart.daily_market_mart", "mart", "step3_mart",
     "Витрина: признаки суток d и цели суток d+1"),
    ("mart.model_metrics", "mart", "step5_model",
     "Ошибки моделей в каждом запуске"),
    ("mart.forecasts", "mart", "step5_model",
     "Прогнозы: проверочные (2025+) и на завтра"),
    ("meta.load_log", "meta", "step1_load", "Журнал загрузок источников"),
    ("meta.quality_log", "meta", "step2_clean, step4_quality",
     "Журнал проверок качества"),
    ("meta.pipeline_runs", "meta", "pipeline", "Журнал запусков конвейера"),
    ("meta.schema_version", "meta", "db",
     "Применённые изменения структуры базы"),
    ("meta.sources", "meta", "step6_metadata",
     "Справочник источников: код в системе и код у источника"),
]

OKX = "OKX API history-candles, BTC-USDT, бар 1Dutc (JSON)"
VOLUME = "Объём торгов"
VOLATILITY = "Волатильность"
USD_RUB = "Курс доллара"
FEAR_GREED = "Индекс страха и жадности"
FED_RATE = "Ставка ФРС"
AS_FEATURE = "на дашборд не выводится, влияет на прогноз как признак модели"
RECHECK = ("step1_load: 14 последних дней запрашиваются заново, "
           "изменения пишутся в hist.factor_versions")

# (показатель, этап, объект, что происходит)
LINEAGE = [
    (VOLUME, "Источник", OKX, "поле vol: объём за сутки в BTC"),
    (VOLUME, "Загрузка", "raw.okx_candles.volume_btc",
     "step1_load: только закрытые сутки (confirm = 1), текст без изменений"),
    (VOLUME, "Преобразование", "step2_clean",
     "текст → число, проверки: не пусто, число, не отрицательный"),
    (VOLUME, "Слой хранения", "clean.okx_candles.volume_btc",
     "проверенное значение"),
    (VOLUME, "Витрина", "mart.daily_market_mart.target_volume",
     "step3_mart: объём суток d+1 как цель для строки суток d"),
    (VOLUME, "Показатель", "mart.forecasts (target = volume)",
     "step5_model: прогноз лучшей модели"),
    (VOLUME, "Дашборд", "mart.v_tomorrow → карточка «Объём завтра, BTC»",
     "предметный дашборд Superset"),

    (VOLATILITY, "Источник", OKX,
     "поля h и l: максимум и минимум цены за сутки"),
    (VOLATILITY, "Загрузка", "raw.okx_candles.high, low",
     "step1_load: только закрытые сутки, текст без изменений"),
    (VOLATILITY, "Преобразование", "step2_clean",
     "текст → число, проверки: цена в диапазоне, low ≤ open, close ≤ high"),
    (VOLATILITY, "Слой хранения", "clean.okx_candles.high, low",
     "проверенные значения"),
    (VOLATILITY, "Витрина", "mart.daily_market_mart.volatility",
     "step3_mart: |ln(high / low)| / (2·√ln 2)"),
    (VOLATILITY, "Показатель", "mart.forecasts (target = volatility)",
     "step5_model: прогноз лучшей модели"),
    (VOLATILITY, "Дашборд",
     "mart.v_tomorrow → карточка «Волатильность завтра»",
     "предметный дашборд Superset"),

    (USD_RUB, "Источник", "Банк России XML_dynamic, код R01235 (XML)",
     "поля Nominal и Value"),
    (USD_RUB, "Загрузка", "raw.cbr_usd_rub.value",
     "step1_load: текст с запятой"),
    (USD_RUB, "Преобразование", "step2_clean",
     "запятая → точка, курс / номинал"),
    (USD_RUB, "Слой хранения", "clean.cbr_usd_rub.usd_rub",
     "рублей за 1 доллар"),
    (USD_RUB, "Витрина", "mart.daily_market_mart.usd_rub",
     "step3_mart: последний курс, действующий на сутки d"),
    (USD_RUB, "Показатель", "признак моделей ridge и boosting",
     "step5_model"),
    (USD_RUB, "Дашборд", "нет", AS_FEATURE),

    (FEAR_GREED, "Источник", "alternative.me /fng/ (JSON)", "поле value"),
    (FEAR_GREED, "Загрузка", "raw.fear_greed.value", RECHECK),
    (FEAR_GREED, "Преобразование", "step2_clean",
     "текст → целое, проверка диапазона 0–100"),
    (FEAR_GREED, "Слой хранения", "clean.fear_greed.value", "индекс 0–100"),
    (FEAR_GREED, "Витрина", "mart.daily_market_mart.fear_greed",
     "step3_mart: значение, опубликованное к концу суток d"),
    (FEAR_GREED, "Показатель", "признак моделей ridge и boosting",
     "step5_model"),
    (FEAR_GREED, "Дашборд", "нет", AS_FEATURE),

    (FED_RATE, "Источник", "FRED fredgraph.csv, ряд DFF (CSV)",
     "столбец DFF"),
    (FED_RATE, "Загрузка", "raw.fed_rate.value", RECHECK),
    (FED_RATE, "Преобразование", "step2_clean",
     "текст → число, проверка диапазона 0–25 %"),
    (FED_RATE, "Слой хранения", "clean.fed_rate.rate_pct", "% годовых"),
    (FED_RATE, "Витрина", "mart.daily_market_mart.fed_rate",
     "step3_mart: ставка за день x доступна со следующего рабочего дня"),
    (FED_RATE, "Показатель", "признак моделей ridge и boosting",
     "step5_model"),
    (FED_RATE, "Дашборд", "нет", AS_FEATURE),
]


def save_catalog(engine):
    with engine.begin() as conn:
        run_sql(conn, "DELETE FROM meta.sources")
        for source, title, data_format, external_id, raw_table in SOURCES:
            run_sql(conn, """
                INSERT INTO meta.sources
                    (source, title, data_format, external_id, raw_table)
                VALUES
                    (:source, :title, :data_format, :external_id, :raw_table)
            """, {"source": source, "title": title, "data_format": data_format,
                  "external_id": external_id, "raw_table": raw_table})

        run_sql(conn, "DELETE FROM meta.datasets")
        for dataset, layer, updated_by, description in DATASETS:
            run_sql(conn, """
                INSERT INTO meta.datasets
                    (dataset, layer, description, updated_by)
                VALUES (:dataset, :layer, :description, :updated_by)
            """, {"dataset": dataset, "layer": layer,
                  "description": description, "updated_by": updated_by})

        run_sql(conn, "DELETE FROM meta.lineage")
        for indicator, stage, object_name, description in LINEAGE:
            run_sql(conn, """
                INSERT INTO meta.lineage
                    (indicator, step_no, stage, object_name, description)
                VALUES
                    (:indicator, :step_no, :stage, :object_name, :description)
            """, {"indicator": indicator, "step_no": STAGES.index(stage) + 1,
                  "stage": stage, "object_name": object_name,
                  "description": description})
    return {"источников": len(SOURCES), "таблиц в каталоге": len(DATASETS),
            "шагов происхождения": len(LINEAGE)}


# представления пересоздаются при каждом запуске, только в PostgreSQL
def create_views(engine):
    if engine.dialect.name != "postgresql":
        return 0
    commands = VIEWS_FILE.read_text(encoding="utf-8").split(";")
    count = 0
    with engine.begin() as conn:
        for command in commands:
            if command.strip():
                run_sql(conn, command)
                if "CREATE VIEW" in command:
                    count += 1
    return count


# роль bi_reader для Superset, только чтение mart и meta
def grant_bi_reader(engine):
    password = os.environ.get("BI_READER_PASSWORD")
    if engine.dialect.name != "postgresql" or not password:
        return
    password = password.replace("'", "''")
    with engine.begin() as conn:
        exists = read_value(conn, "SELECT count(*) FROM pg_roles "
                                  "WHERE rolname = 'bi_reader'")
        if exists:
            command = "ALTER ROLE"
        else:
            command = "CREATE ROLE"
        run_sql(conn, f"{command} bi_reader WITH LOGIN PASSWORD '{password}'")
        for schema in ["mart", "meta"]:
            run_sql(conn, f"GRANT USAGE ON SCHEMA {schema} TO bi_reader")
            run_sql(conn, "GRANT SELECT ON ALL TABLES "
                          f"IN SCHEMA {schema} TO bi_reader")


def update_metadata(engine):
    result = save_catalog(engine)
    result["представлений"] = create_views(engine)
    grant_bi_reader(engine)
    return result


# путь показателя и его значения в raw, clean, витрине и прогнозе на дату
def trace(engine, indicator, day):
    names = {"volume": VOLUME, "volatility": VOLATILITY}
    params = {"day": day}
    with engine.begin() as conn:
        chain = read_table(conn, """
            SELECT step_no, stage, object_name, description FROM meta.lineage
            WHERE indicator = :indicator ORDER BY step_no
        """, {"indicator": names[indicator]})
        raw = read_table(conn, """
            SELECT high, low, volume_btc FROM raw.okx_candles
            WHERE candle_date = :day
        """, params)
        clean = read_table(conn, """
            SELECT high, low, volume_btc FROM clean.okx_candles
            WHERE candle_date = :day
        """, params)
        mart = read_table(conn, """
            SELECT volume_btc, volatility, target_volume, target_volatility
            FROM mart.daily_market_mart WHERE candle_date = :day
        """, params)
        forecast = read_table(conn, """
            SELECT run_id, model_name, forecast, fact FROM mart.forecasts
            WHERE target = :target AND target_date = :day
            ORDER BY run_id DESC
        """, {"target": indicator, "day": day + timedelta(days=1)})

    print(f"Показатель: {names[indicator]}, сутки {day}\n")
    for row in chain.itertuples():
        print(f"{row.step_no}. {row.stage}: {row.object_name}")
        print(f"   {row.description}")
    print("\nЗначения на каждом шаге:")
    print("raw (текст):\n", raw.to_string(index=False))
    print("clean (числа):\n", clean.to_string(index=False))
    print("витрина:\n", mart.to_string(index=False))
    print(f"прогноз на {day + timedelta(days=1)} (последний запуск):\n",
          forecast.head(1).to_string(index=False))


if __name__ == "__main__":
    indicator = sys.argv[1]
    day = date.fromisoformat(sys.argv[2])
    engine = connect()
    create_tables(engine)
    update_metadata(engine)
    trace(engine, indicator, day)

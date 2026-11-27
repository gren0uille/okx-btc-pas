# шаг 1: загрузка источников в слой raw
# запуск отдельно: python -m okx_btc_pas.step1_load

from datetime import date, timedelta

from . import sources
from .db import (connect, create_tables, new_run_id, now, read_value,
                 run_sql, to_date)

FIRST_DATE = date(2018, 1, 1)   # с какой даты грузить историю
RECHECK_DAYS = 14               # столько дней индекса и ставки берём заново

# таблица, столбец даты, функция скачивания,
# может ли источник исправить прошлое
SOURCES = {
    "okx": {"table": "raw.okx_candles", "date_column": "candle_date",
            "fetch": sources.fetch_okx, "can_be_revised": False},
    "cbr": {"table": "raw.cbr_usd_rub", "date_column": "rate_date",
            "fetch": sources.fetch_cbr, "can_be_revised": False},
    "fear_greed": {"table": "raw.fear_greed", "date_column": "index_date",
                   "fetch": sources.fetch_fear_greed, "can_be_revised": True},
    "fed_rate": {"table": "raw.fed_rate", "date_column": "rate_date",
                 "fetch": sources.fetch_fed_rate, "can_be_revised": True},
}


def last_loaded_date(conn, table, date_column):
    return to_date(read_value(conn, f"SELECT max({date_column}) FROM {table}"))


# вставка строки, если такая дата уже есть, строка пропускается
def insert_row(conn, table, date_column, row):
    columns = ", ".join(row.keys())
    placeholders = ", ".join(":" + name for name in row.keys())
    result = run_sql(conn, f"""
        INSERT INTO {table} ({columns}) VALUES ({placeholders})
        ON CONFLICT ({date_column}) DO NOTHING
    """, row)
    return result.rowcount == 1


# новая версия значения в hist, прежняя версия закрывается
def save_version(conn, factor, day, value, run_id):
    moment = now()
    last_version = read_value(conn, """
        SELECT max(version) FROM hist.factor_versions
        WHERE factor = :factor AND factor_date = :day
    """, {"factor": factor, "day": day})
    if last_version is None:
        last_version = 0

    run_sql(conn, """
        UPDATE hist.factor_versions SET valid_to = :moment, is_current = false
        WHERE factor = :factor AND factor_date = :day AND is_current = true
    """, {"moment": moment, "factor": factor, "day": day})
    run_sql(conn, """
        INSERT INTO hist.factor_versions (factor, factor_date, version, value,
                                          valid_from, valid_to, is_current,
                                          run_id)
        VALUES (:factor, :day, :version, :value, :moment, NULL, true, :run_id)
    """, {"factor": factor, "day": day, "version": last_version + 1,
          "value": value, "moment": moment, "run_id": run_id})


# строка индекса или ставки ФРС: новая дата, исправленное значение
# или без изменений
def save_revisable_row(conn, factor, table, date_column, row, run_id):
    day = row[date_column]
    old = run_sql(conn, f"""
        SELECT value FROM {table} WHERE {date_column} = :day
    """, {"day": day}).first()

    if old is None:
        insert_row(conn, table, date_column, row)
        save_version(conn, factor, day, row["value"], run_id)
        return "added"

    if old.value == row["value"]:
        return "same"

    assignments = ", ".join(f"{name} = :{name}" for name in row.keys())
    run_sql(conn, f"""
        UPDATE {table} SET {assignments} WHERE {date_column} = :{date_column}
    """, row)
    save_version(conn, factor, day, row["value"], run_id)
    return "updated"


# загрузка одного источника в одной транзакции и запись в журнал загрузок
def load_source(engine, name, run_id, session=None):
    settings = SOURCES[name]
    table = settings["table"]
    date_column = settings["date_column"]
    if session is None:
        session = sources.make_session()
    end = now().date() - timedelta(days=1)   # только завершённые сутки

    started = now()
    received = added = updated = 0
    status, error = "успешно", None
    try:
        with engine.begin() as conn:
            # с какой даты запрашивать
            last_date = last_loaded_date(conn, table, date_column)
            if last_date is None:
                start = FIRST_DATE
            elif settings["can_be_revised"]:
                start = last_date - timedelta(days=RECHECK_DAYS)
            else:
                start = last_date + timedelta(days=1)

            rows = []
            if start <= end:
                rows = settings["fetch"](session, start, end)
            received = len(rows)

            for row in rows:
                row["loaded_at"] = started
                if settings["can_be_revised"]:
                    result = save_revisable_row(conn, name, table,
                                                date_column, row, run_id)
                    if result == "added":
                        added += 1
                    if result == "updated":
                        updated += 1
                else:
                    if insert_row(conn, table, date_column, row):
                        added += 1
    except Exception as exc:
        # транзакция откатилась, ничего не добавлено
        status, error = "ошибка", f"{type(exc).__name__}: {exc}"[:1000]
        added = updated = 0

    with engine.begin() as conn:
        run_sql(conn, """
            INSERT INTO meta.load_log
                (run_id, source, started_at, status, rows_received,
                 rows_added, rows_updated, last_date, error_message)
            VALUES
                (:run_id, :source, :started_at, :status, :received,
                 :added, :updated, :last_date, :error)
        """, {"run_id": run_id, "source": name, "started_at": started,
              "status": status, "received": received, "added": added,
              "updated": updated, "error": error,
              "last_date": last_loaded_date(conn, table, date_column)})

    return {"источник": name, "статус": status, "получено": received,
            "добавлено": added, "исправлено": updated, "ошибка": error}


# сбой одного источника не останавливает остальные
def load_all_sources(engine, run_id, session=None):
    results = []
    for name in SOURCES:
        results.append(load_source(engine, name, run_id, session))
    return results


if __name__ == "__main__":
    engine = connect()
    create_tables(engine)
    for result in load_all_sources(engine, run_id=new_run_id()):
        print(result)

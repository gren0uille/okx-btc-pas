# шаг 2: текст из raw превращается в проверенные числа в clean,
# плохие строки уходят в журнал качества
# запуск отдельно: python -m okx_btc_pas.step2_clean

import pandas as pd

from .db import (connect, create_tables, new_run_id, read_table, run_sql,
                 save_check)

# цена BTC вне этих границ считается ошибкой данных
MIN_PRICE = 1
MAX_PRICE = 100_000_000
PRICES = ["open", "high", "low", "close"]


# пишем в журнал строки, не прошедшие проверки,
# и возвращаем отметку плохой строки
# checks: список (название, тип проверки, отметка нарушения)
def reject_bad_rows(conn, run_id, table_name, data, date_column, checks):
    is_bad = pd.Series(False, index=data.index)
    for check_name, check_type, violated in checks:
        for index in data.index[violated]:
            day = data.loc[index, date_column]
            save_check(conn, run_id, table_name, check_name, check_type,
                       passed=False, severity="предупреждение",
                       details=f"строка {day} не принята в clean")
        is_bad = is_bad | violated

    rejected = int(is_bad.sum())
    save_check(conn, run_id, table_name, "итог построчных проверок",
               "допустимость", passed=rejected == 0,
               severity="предупреждение",
               details=f"проверено {len(data)}, принято {len(data) - rejected}"
                       f", отброшено {rejected}")
    return is_bad


# перезапись таблицы clean целиком
def replace_table(conn, table, schema, data):
    run_sql(conn, f"DELETE FROM {schema}.{table}")
    data.to_sql(table, conn, schema=schema, if_exists="append", index=False)


def clean_okx(conn, run_id):
    raw = read_table(conn, "SELECT * FROM raw.okx_candles "
                           "ORDER BY candle_date")
    numbers = PRICES + ["volume_btc"]

    data = pd.DataFrame({"candle_date": raw["candle_date"]})
    for column in numbers:
        # не число превращается в пустое значение
        data[column] = pd.to_numeric(raw[column], errors="coerce")

    is_empty = raw[numbers].isna().any(axis=1)
    not_a_number = data[numbers].isna().any(axis=1) & ~is_empty
    price_out_of_range = ((data[PRICES] < MIN_PRICE).any(axis=1)
                          | (data[PRICES] > MAX_PRICE).any(axis=1))
    negative_volume = data["volume_btc"] < 0
    # open и close должны лежать между low и high
    impossible_candle = ((data["high"] < data["low"])
                         | (data["open"] > data["high"])
                         | (data["open"] < data["low"])
                         | (data["close"] > data["high"])
                         | (data["close"] < data["low"]))

    checks = [
        ("пустое поле свечи", "полнота", is_empty),
        ("значение не является числом", "соответствие типов", not_a_number),
        ("цена вне 1 – 100 000 000", "диапазон", price_out_of_range),
        ("отрицательный объём", "диапазон", negative_volume),
        ("open/close вне [low; high]", "допустимость", impossible_candle),
    ]
    is_bad = reject_bad_rows(conn, run_id, "clean.okx_candles", data,
                             "candle_date", checks)
    replace_table(conn, "okx_candles", "clean", data[~is_bad])
    return int((~is_bad).sum())


def clean_cbr(conn, run_id):
    raw = read_table(conn, "SELECT * FROM raw.cbr_usd_rub ORDER BY rate_date")
    # в XML дробная часть через запятую: 56,9286
    value = pd.to_numeric(raw["value"].str.replace(",", "."),
                          errors="coerce")
    nominal = pd.to_numeric(raw["nominal"], errors="coerce")

    data = pd.DataFrame({"rate_date": raw["rate_date"],
                         "usd_rub": value / nominal})

    is_empty = raw["value"].isna() | raw["nominal"].isna()
    not_a_number = (value.isna() | nominal.isna()) & ~is_empty
    not_positive = (value <= 0) | (nominal <= 0)

    checks = [
        ("пустой курс или номинал", "полнота", is_empty),
        ("курс не является числом", "соответствие типов", not_a_number),
        ("курс или номинал не больше нуля", "диапазон", not_positive),
    ]
    is_bad = reject_bad_rows(conn, run_id, "clean.cbr_usd_rub", data,
                             "rate_date", checks)
    replace_table(conn, "cbr_usd_rub", "clean", data[~is_bad])
    return int((~is_bad).sum())


def clean_fear_greed(conn, run_id):
    raw = read_table(conn, "SELECT * FROM raw.fear_greed ORDER BY index_date")
    value = pd.to_numeric(raw["value"], errors="coerce")

    data = pd.DataFrame({"index_date": raw["index_date"], "value": value,
                         "classification": raw["classification"]})

    is_empty = raw["value"].isna()
    not_a_number = value.isna() & ~is_empty
    out_of_range = (value < 0) | (value > 100)

    checks = [
        ("пустое значение индекса", "полнота", is_empty),
        ("индекс не является числом", "соответствие типов", not_a_number),
        ("индекс вне 0 – 100", "диапазон", out_of_range),
    ]
    is_bad = reject_bad_rows(conn, run_id, "clean.fear_greed", data,
                             "index_date", checks)
    good = data[~is_bad].copy()
    good["value"] = good["value"].astype(int)
    replace_table(conn, "fear_greed", "clean", good)
    return len(good)


def clean_fed_rate(conn, run_id):
    raw = read_table(conn, "SELECT * FROM raw.fed_rate ORDER BY rate_date")
    # пропуск FRED обозначает точкой
    is_empty = raw["value"].isna() | (raw["value"] == ".")
    rate = pd.to_numeric(raw["value"], errors="coerce")

    data = pd.DataFrame({"rate_date": raw["rate_date"], "rate_pct": rate})

    not_a_number = rate.isna() & ~is_empty
    # за всю историю ставка не выходила за 0–25 %
    out_of_range = (rate < 0) | (rate > 25)

    checks = [
        ("ставка не опубликована", "полнота", is_empty),
        ("ставка не является числом", "соответствие типов", not_a_number),
        ("ставка вне 0 – 25 %", "диапазон", out_of_range),
    ]
    is_bad = reject_bad_rows(conn, run_id, "clean.fed_rate", data,
                             "rate_date", checks)
    replace_table(conn, "fed_rate", "clean", data[~is_bad])
    return int((~is_bad).sum())


def build_clean(engine, run_id):
    with engine.begin() as conn:
        return {
            "okx": clean_okx(conn, run_id),
            "cbr": clean_cbr(conn, run_id),
            "fear_greed": clean_fear_greed(conn, run_id),
            "fed_rate": clean_fed_rate(conn, run_id),
        }


if __name__ == "__main__":
    engine = connect()
    create_tables(engine)
    print("Принято строк:", build_clean(engine, run_id=new_run_id()))

# шаг 4: проверки таблиц целиком, критичная ошибка останавливает прогноз
# запуск отдельно: python -m okx_btc_pas.step4_quality

from datetime import timedelta

from .db import (connect, create_tables, new_run_id, now, read_value,
                 save_check, to_date)

CRITICAL = "критично"
WARNING = "предупреждение"

# (таблица, столбец даты, на сколько дней можно отстать от вчерашнего дня)
# ЦБ не публикует курс в выходные и праздники, дольше всего в январе
FRESHNESS = [
    ("raw.okx_candles", "candle_date", 1),
    ("raw.fear_greed", "index_date", 1),
    ("raw.fed_rate", "rate_date", 4),
    ("raw.cbr_usd_rub", "rate_date", 12),
]
MAX_REJECTED_SHARE = 0.01        # не более 1 % отброшенных свечей OKX
MAX_MISSING_FACTOR_SHARE = 0.05  # не более 5 % пропусков фактора за год


# запись проверки в журнал и в список результатов
def check(conn, run_id, results, table, name, check_type, severity,
          passed, details):
    save_check(conn, run_id, table, name, check_type, passed, severity,
               details)
    results.append({"таблица": table, "проверка": name,
                    "пройдена": bool(passed), "важность": severity,
                    "подробности": details})


def run_quality_checks(engine, run_id):
    results = []
    today = now().date()

    with engine.begin() as conn:
        # актуальность: данные загружены по вчерашний день
        for table, column, allowed in FRESHNESS:
            last = to_date(read_value(conn,
                                      f"SELECT max({column}) FROM {table}"))
            if last is None:
                delay = None
                passed = False
            else:
                delay = (today - timedelta(days=1) - last).days
                passed = delay <= allowed
            # без свечей OKX прогноз невозможен, остальные дополнительные
            if table == "raw.okx_candles":
                severity = CRITICAL
            else:
                severity = WARNING
            check(conn, run_id, results, table, "данные свежие",
                  "актуальность", severity, passed,
                  f"последняя дата {last}, отставание {delay} дн., "
                  f"допустимо {allowed}")

        # уникальность: одна строка на сутки
        for table in ["clean.okx_candles", "mart.daily_market_mart"]:
            duplicates = read_value(conn, "SELECT count(*) - count(DISTINCT "
                                          f"candle_date) FROM {table}")
            check(conn, run_id, results, table, "одна строка на сутки",
                  "уникальность", CRITICAL, duplicates == 0,
                  f"повторов дат: {duplicates}")

        # полнота: в ряду свечей нет пропущенных суток
        days = read_value(conn, "SELECT count(*) FROM clean.okx_candles")
        first = to_date(read_value(conn, "SELECT min(candle_date) "
                                         "FROM clean.okx_candles"))
        last = to_date(read_value(conn, "SELECT max(candle_date) "
                                        "FROM clean.okx_candles"))
        expected = 0
        if first is not None:
            expected = (last - first).days + 1
        check(conn, run_id, results, "clean.okx_candles",
              "нет пропущенных суток", "полнота", WARNING, days == expected,
              f"суток в ряду {days}, по календарю {expected}")

        # полнота: внешние факторы заполнены за последний год
        since = {"since": today - timedelta(days=365)}
        rows = read_value(conn, "SELECT count(*) FROM mart.daily_market_mart "
                                "WHERE candle_date >= :since", since)
        for column in ["usd_rub", "fear_greed", "fed_rate"]:
            missing = read_value(conn, f"""
                SELECT count(*) FROM mart.daily_market_mart
                WHERE candle_date >= :since AND {column} IS NULL
            """, since)
            share = missing / rows if rows else 1
            check(conn, run_id, results, "mart.daily_market_mart",
                  f"фактор {column} заполнен", "полнота", WARNING,
                  share <= MAX_MISSING_FACTOR_SHARE,
                  f"пропусков за год: {missing} из {rows}")

        # допустимость: на шаге 2 отброшено не больше 1 % свечей
        raw_rows = read_value(conn, "SELECT count(*) FROM raw.okx_candles")
        clean_rows = read_value(conn, "SELECT count(*) FROM clean.okx_candles")
        rejected = raw_rows - clean_rows
        share = rejected / raw_rows if raw_rows else 0
        check(conn, run_id, results, "clean.okx_candles",
              "мало отброшенных строк", "допустимость", CRITICAL,
              share <= MAX_REJECTED_SHARE,
              f"raw {raw_rows}, clean {clean_rows}, "
              f"отброшено {rejected} ({share:.2%})")

        # ссылочная целостность: каждая строка есть в предыдущем слое
        orphans = read_value(conn, """
            SELECT count(*) FROM clean.okx_candles
            WHERE candle_date NOT IN (SELECT candle_date FROM raw.okx_candles)
        """)
        check(conn, run_id, results, "clean.okx_candles",
              "все сутки есть в raw", "ссылочная целостность", CRITICAL,
              orphans == 0, f"строк без пары в raw: {orphans}")
        orphans = read_value(conn, """
            SELECT count(*) FROM mart.daily_market_mart
            WHERE candle_date NOT IN
                (SELECT candle_date FROM clean.okx_candles)
        """)
        check(conn, run_id, results, "mart.daily_market_mart",
              "все сутки есть в clean", "ссылочная целостность", CRITICAL,
              orphans == 0, f"строк без пары в clean: {orphans}")

        # диапазон: объём и волатильность не отрицательные
        negative = read_value(conn, """
            SELECT count(*) FROM mart.daily_market_mart
            WHERE volume_btc < 0 OR volatility < 0
        """)
        check(conn, run_id, results, "mart.daily_market_mart",
              "объём и волатильность ≥ 0", "диапазон", CRITICAL,
              negative == 0, f"отрицательных значений: {negative}")

    critical = 0
    for result in results:
        if not result["пройдена"] and result["важность"] == CRITICAL:
            critical += 1
    return {"проверок": len(results), "критичных ошибок": critical,
            "все результаты": results}


if __name__ == "__main__":
    engine = connect()
    create_tables(engine)
    summary = run_quality_checks(engine, run_id=new_run_id())
    for result in summary["все результаты"]:
        print(result)

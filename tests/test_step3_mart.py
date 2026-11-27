# шаг 3: формула волатильности и отсутствие сведений из будущего

import math
from datetime import date, timedelta

import pandas as pd

from okx_btc_pas.db import read_table, run_sql
from okx_btc_pas.step3_mart import build_mart, parkinson


def add_days(conn, first_day, volumes):
    for i, volume in enumerate(volumes):
        run_sql(conn, """
            INSERT INTO clean.okx_candles
                (candle_date, open, high, low, close, volume_btc)
            VALUES (:day, 100, 110, 90, 100, :volume)
        """, {"day": first_day + timedelta(days=i), "volume": volume})


def read_mart(engine):
    with engine.begin() as conn:
        return read_table(conn, "SELECT * FROM mart.daily_market_mart "
                                "ORDER BY candle_date")


def test_parkinson_formula():
    expected = abs(math.log(110 / 90)) / (2 * math.sqrt(math.log(2)))
    assert abs(parkinson(110, 90) - expected) < 1e-12


def test_target_is_next_day_and_means_exclude_today(engine):
    volumes = [10, 20, 30, 40, 50, 60, 70, 80, 1000]
    with engine.begin() as conn:
        add_days(conn, date(2026, 1, 1), volumes)
    build_mart(engine)
    mart = read_mart(engine)

    # цель строки 1 января это объём 2 января
    assert mart["target_volume"].iloc[0] == 20
    # у последних суток цели ещё нет
    assert pd.isna(mart["target_volume"].iloc[-1])
    # среднее за 7 дней по прошлым дням, без 1000
    assert mart["volume_mean_7"].iloc[-1] == sum(volumes[1:8]) / 7


def test_fed_rate_for_friday_is_known_only_on_monday(engine):
    with engine.begin() as conn:
        # 1 января 2026 четверг, 2 января пятница
        add_days(conn, date(2026, 1, 1), [1] * 10)
        run_sql(conn, "INSERT INTO clean.fed_rate "
                      "VALUES ('2026-01-01', 4.0)")
        run_sql(conn, "INSERT INTO clean.fed_rate "
                      "VALUES ('2026-01-02', 5.0)")
    build_mart(engine)
    mart = read_mart(engine).set_index("candle_date")

    # ставку за четверг узнаём в пятницу, за пятницу в понедельник
    assert pd.isna(mart.loc["2026-01-01", "fed_rate"])
    assert mart.loc["2026-01-02", "fed_rate"] == 4.0
    assert mart.loc["2026-01-03", "fed_rate"] == 4.0
    assert mart.loc["2026-01-05", "fed_rate"] == 5.0

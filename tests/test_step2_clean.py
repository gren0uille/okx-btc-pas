# шаг 2: плохие строки не попадают в clean и пишутся в журнал

from datetime import date, datetime, timezone

from okx_btc_pas.db import read_table, read_value, run_sql
from okx_btc_pas.step2_clean import build_clean

LOADED = datetime(2026, 1, 1, tzinfo=timezone.utc)


def add_candle(conn, day, open_, high, low, close, volume):
    run_sql(conn, """
        INSERT INTO raw.okx_candles
            (candle_date, open, high, low, close, volume_btc, loaded_at)
        VALUES (:day, :open, :high, :low, :close, :volume, :loaded)
    """, {"day": day, "open": open_, "high": high, "low": low,
          "close": close, "volume": volume, "loaded": LOADED})


def test_bad_candles_are_rejected_and_logged(engine):
    with engine.begin() as conn:
        # хорошая свеча
        add_candle(conn, date(2026, 1, 1), "100", "110", "90", "105", "5")
        # объём не число
        add_candle(conn, date(2026, 1, 2), "100", "110", "90", "105", "abc")
        # high меньше low
        add_candle(conn, date(2026, 1, 3), "100", "80", "90", "105", "5")
        # отрицательный объём
        add_candle(conn, date(2026, 1, 4), "100", "110", "90", "105", "-1")
        # пустое поле
        add_candle(conn, date(2026, 1, 5), "100", None, "90", "105", "5")

    result = build_clean(engine, "run1")

    assert result["okx"] == 1
    with engine.begin() as conn:
        log = read_table(conn, "SELECT check_type, details "
                               "FROM meta.quality_log WHERE passed = 0")
    assert set(log["check_type"]) == {"соответствие типов", "допустимость",
                                      "диапазон", "полнота"}
    assert any("2026-01-02" in text for text in log["details"])


def test_cbr_rate_with_comma_and_nominal(engine):
    with engine.begin() as conn:
        run_sql(conn, """
            INSERT INTO raw.cbr_usd_rub (rate_date, nominal, value, loaded_at)
            VALUES ('2026-01-01', '10', '905,5', :loaded)
        """, {"loaded": LOADED})

    build_clean(engine, "run1")

    with engine.begin() as conn:
        rate = read_value(conn, "SELECT usd_rub FROM clean.cbr_usd_rub")
    assert rate == 90.55


def test_repeat_clean_gives_same_result(engine):
    with engine.begin() as conn:
        add_candle(conn, date(2026, 1, 1), "100", "110", "90", "105", "5")
    build_clean(engine, "run1")
    build_clean(engine, "run2")

    with engine.begin() as conn:
        rows = read_value(conn, "SELECT count(*) FROM clean.okx_candles")
    assert rows == 1

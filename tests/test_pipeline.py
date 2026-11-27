# конвейер целиком на придуманных данных

from datetime import timedelta

from conftest import FakeSession, yesterday
from okx_btc_pas.db import read_table, read_value
from okx_btc_pas.pipeline import run_pipeline


def test_full_run_builds_forecast(engine, session):
    result = run_pipeline(engine, session)

    assert result["статус"] == "успешно", result["ошибка"]
    with engine.begin() as conn:
        metrics = read_table(conn, "SELECT * FROM mart.model_metrics")
        tomorrow = read_table(conn, "SELECT * FROM mart.forecasts "
                                    "WHERE kind = 'на завтра'")
        failed = read_value(conn, "SELECT count(*) FROM meta.quality_log "
                                  "WHERE passed = 0")
        sources = read_value(conn, "SELECT count(*) FROM meta.sources")
        first_check = read_value(conn, "SELECT min(target_date) "
                                       "FROM mart.forecasts "
                                       "WHERE kind = 'проверка'")

    # 3 модели × 2 показателя, у каждого показателя одна лучшая модель
    assert len(metrics) == 6
    assert metrics.groupby("target")["is_best"].sum().tolist() == [1, 1]
    assert len(tomorrow) == 2
    tomorrow_date = str(yesterday() + timedelta(days=1))
    assert str(tomorrow["target_date"].iloc[0]) == tomorrow_date
    assert failed == 0
    assert sources == 4
    # итоговая проверка только на 2025 году и позже
    assert first_check >= "2025-01-01"


def test_repeat_run_does_not_duplicate_data(engine, session):
    run_pipeline(engine, session)
    run_pipeline(engine, session)

    with engine.begin() as conn:
        raw = read_value(conn, "SELECT count(*) FROM raw.okx_candles")
        mart = read_value(conn, "SELECT count(*) FROM mart.daily_market_mart")
    assert raw == mart


def test_stale_okx_stops_before_forecast(engine):
    old_data = FakeSession(last_day=yesterday() - timedelta(days=5))
    result = run_pipeline(engine, old_data)

    assert result["статус"] == "остановлен проверкой качества"
    with engine.begin() as conn:
        assert read_value(conn, "SELECT count(*) FROM mart.forecasts") == 0

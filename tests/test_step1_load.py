# шаг 1: инкрементальность, идемпотентность, сбои, история исправлений

from datetime import timedelta

from conftest import FakeSession, yesterday
from okx_btc_pas.db import read_table, read_value
from okx_btc_pas.step1_load import load_all_sources, load_source


def count(engine, sql):
    with engine.begin() as conn:
        return read_value(conn, sql)


def test_repeat_run_adds_nothing(engine, session):
    first = load_source(engine, "okx", "run1", session)
    second = load_source(engine, "okx", "run2", session)

    assert first["добавлено"] > 3000
    assert second["добавлено"] == 0
    rows = count(engine, "SELECT count(*) FROM raw.okx_candles")
    assert rows == first["добавлено"]


def test_only_new_day_is_requested(engine):
    day_before = yesterday() - timedelta(days=1)
    load_source(engine, "okx", "run1", FakeSession(last_day=day_before))
    result = load_source(engine, "okx", "run2", FakeSession())

    assert result["получено"] == 1
    assert result["добавлено"] == 1


def test_failed_source_is_logged_and_others_continue(engine):
    session = FakeSession(broken_source="cbr")
    results = load_all_sources(engine, "run1", session)

    statuses = {}
    for result in results:
        statuses[result["источник"]] = result["статус"]
    assert statuses == {"okx": "успешно", "cbr": "ошибка",
                        "fear_greed": "успешно", "fed_rate": "успешно"}
    assert count(engine, "SELECT count(*) FROM raw.cbr_usd_rub") == 0
    failed = count(engine, "SELECT count(*) FROM meta.load_log "
                           "WHERE status = 'ошибка'")
    assert failed == 1


def test_revised_value_is_kept_in_history(engine):
    day = yesterday() - timedelta(days=3)
    load_source(engine, "fear_greed", "run1", FakeSession())
    session = FakeSession(fear_greed_fix={day: 77})
    result = load_source(engine, "fear_greed", "run2", session)

    assert result["исправлено"] == 1
    with engine.begin() as conn:
        versions = read_table(conn, """
            SELECT version, value, is_current, valid_to
            FROM hist.factor_versions
            WHERE factor = 'fear_greed' AND factor_date = :day
            ORDER BY version
        """, {"day": day})
        new_value = read_value(conn, "SELECT value FROM raw.fear_greed "
                                     "WHERE index_date = :day", {"day": day})

    assert versions["value"].tolist() == ["50", "77"]
    assert versions["is_current"].tolist() == [0, 1]
    assert versions["valid_to"].iloc[0] is not None   # старая версия закрыта
    assert new_value == "77"

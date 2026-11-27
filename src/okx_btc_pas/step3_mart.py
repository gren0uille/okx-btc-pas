# шаг 3: витрина, одна строка на сутки d, признаки суток d и цели суток d+1
# запуск отдельно: python -m okx_btc_pas.step3_mart

import numpy as np
import pandas as pd

from .db import connect, create_tables, read_table, run_sql

# волатильность Паркинсона: |ln(high / low)| / (2·√ln 2)
PARKINSON_SCALE = 2 * np.sqrt(np.log(2))


def parkinson(high, low):
    return np.abs(np.log(high / low)) / PARKINSON_SCALE


# к каждым суткам последнее значение фактора, уже доступное в эти сутки
# (поиск только назад по дате)
def add_factor(mart, factor, column):
    factor = factor.sort_values("available_date")
    mart = pd.merge_asof(mart, factor[["available_date", column]],
                         left_on="candle_date", right_on="available_date",
                         direction="backward")
    return mart.drop(columns="available_date")


def build_mart(engine):
    with engine.begin() as conn:
        candles = read_table(conn, "SELECT * FROM clean.okx_candles "
                                   "ORDER BY candle_date")
        cbr = read_table(conn, "SELECT rate_date, usd_rub "
                               "FROM clean.cbr_usd_rub")
        fear_greed = read_table(conn, "SELECT index_date, value AS fear_greed "
                                      "FROM clean.fear_greed")
        fed = read_table(conn, "SELECT rate_date, rate_pct AS fed_rate "
                               "FROM clean.fed_rate")

        mart = pd.DataFrame()
        mart["candle_date"] = pd.to_datetime(candles["candle_date"])
        mart["volume_btc"] = candles["volume_btc"]
        mart["volatility"] = parkinson(candles["high"], candles["low"])
        mart["close"] = candles["close"]
        mart["log_return"] = np.log(mart["close"] / mart["close"].shift(1))
        mart["day_of_week"] = mart["candle_date"].dt.dayofweek
        mart["month"] = mart["candle_date"].dt.month

        # прошлые значения и средние, окно d-7 … d-1 без текущего дня
        volume = mart["volume_btc"]
        mart["volume_lag_1"] = volume.shift(1)
        mart["volume_lag_7"] = volume.shift(7)
        mart["volume_mean_7"] = volume.shift(1).rolling(7).mean()
        mart["volume_mean_30"] = volume.shift(1).rolling(30).mean()

        volatility = mart["volatility"]
        mart["volatility_lag_1"] = volatility.shift(1)
        mart["volatility_lag_7"] = volatility.shift(7)
        mart["volatility_mean_7"] = volatility.shift(1).rolling(7).mean()
        mart["volatility_mean_30"] = volatility.shift(1).rolling(30).mean()

        # дата, с которой фактор известен: курс ЦБ и индекс в свой день,
        # ставка ФРС на следующий рабочий день
        cbr["available_date"] = pd.to_datetime(cbr["rate_date"])
        fear_greed["available_date"] = pd.to_datetime(fear_greed["index_date"])
        fed["available_date"] = (pd.to_datetime(fed["rate_date"])
                                 + pd.offsets.BDay(1))
        mart = add_factor(mart, cbr, "usd_rub")
        mart = add_factor(mart, fear_greed, "fear_greed")
        mart = add_factor(mart, fed, "fed_rate")

        # цели: значения следующих суток, если следующая строка это d+1
        next_date = mart["candle_date"].shift(-1)
        is_tomorrow = (next_date - mart["candle_date"]).dt.days == 1
        mart["target_day_of_week"] = (mart["day_of_week"] + 1) % 7
        mart["target_volume"] = volume.shift(-1).where(is_tomorrow)
        mart["target_volatility"] = volatility.shift(-1).where(is_tomorrow)

        mart["candle_date"] = mart["candle_date"].dt.date
        run_sql(conn, "DELETE FROM mart.daily_market_mart")
        mart.to_sql("daily_market_mart", conn, schema="mart",
                    if_exists="append", index=False)

    with_target = int(mart["target_volume"].notna().sum())
    return {"строк": len(mart), "с целью": with_target}


if __name__ == "__main__":
    engine = connect()
    create_tables(engine)
    print(build_mart(engine))

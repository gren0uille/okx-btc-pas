# шаг 5: модели naive, ridge и boosting
# обучение 2018–2023, выбор модели на 2024, итоговая проверка на 2025+
# запуск отдельно: python -m okx_btc_pas.step5_model

from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import (mean_absolute_error,
                             mean_absolute_percentage_error, r2_score)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .db import connect, create_tables, new_run_id, read_table, run_sql

VALIDATION_START = pd.Timestamp("2024-01-01")
TEST_START = pd.Timestamp("2025-01-01")
MODELS = ["naive", "ridge", "boosting"]

# для каждого показателя столбец цели и столбец значения сегодня
TARGETS = {
    "volume": {"target": "target_volume", "today": "volume_btc"},
    "volatility": {"target": "target_volatility", "today": "volatility"},
}

VOLUME_FEATURES = ["volume_btc", "volume_lag_1", "volume_lag_7",
                   "volume_mean_7", "volume_mean_30"]
OTHER_FEATURES = ["volatility", "volatility_lag_1", "volatility_lag_7",
                  "volatility_mean_7", "volatility_mean_30", "log_return",
                  "usd_rub", "fear_greed", "fed_rate"]


# таблица признаков для модели
def make_features(rows):
    features = rows[VOLUME_FEATURES + OTHER_FEATURES].copy()
    # логарифм сглаживает всплески объёма
    for column in VOLUME_FEATURES:
        features[column] = np.log1p(features[column])
    # день недели прогнозируемых суток, отдельный столбец 0/1 на каждый день
    for day in range(7):
        is_day = rows["target_day_of_week"] == day
        features[f"next_day_is_{day}"] = is_day.astype(int)
    return features


def train_model(model_name, rows, target):
    if model_name == "naive":
        return None   # базовая модель не обучается
    if model_name == "ridge":
        model = make_pipeline(StandardScaler(), Ridge(alpha=1.0))
    else:
        model = HistGradientBoostingRegressor(max_iter=300,
                                              learning_rate=0.05,
                                              random_state=0)
    # модель учит логарифм цели
    model.fit(make_features(rows), np.log1p(rows[target]))
    return model


def predict(model_name, model, rows, today_column):
    if model_name == "naive":
        return rows[today_column].to_numpy()   # завтра как сегодня
    return np.expm1(model.predict(make_features(rows)))


# деление по времени: обучение, выбор модели, итоговая проверка
def split_by_time(rows):
    day = rows["candle_date"]
    train = rows[day < VALIDATION_START]
    validation = rows[(day >= VALIDATION_START) & (day < TEST_START)]
    test = rows[day >= TEST_START]
    return train, validation, test


def run_models(engine, run_id):
    with engine.begin() as conn:
        mart = read_table(conn, "SELECT * FROM mart.daily_market_mart "
                                "ORDER BY candle_date")
    mart["candle_date"] = pd.to_datetime(mart["candle_date"])

    # строки, где известны все признаки (первые 30 дней выпадают)
    mart = mart.dropna(subset=VOLUME_FEATURES + OTHER_FEATURES)
    with_target = mart.dropna(subset=["target_volume", "target_volatility"])
    train, validation, test = split_by_time(with_target)
    # последние сутки без цели, по ним прогноз на завтра
    last_day = mart[mart["target_volume"].isna()].tail(1)

    metrics_rows = []
    forecast_rows = []
    summary = {}
    for target_name, columns in TARGETS.items():
        target = columns["target"]
        today = columns["today"]

        # 1. обучаем каждую модель на 2018–2023, прогнозируем 2024 и 2025+
        results = {}
        for name in MODELS:
            model = train_model(name, train, target)
            results[name] = {
                "validation": predict(name, model, validation, today),
                "test": predict(name, model, test, today),
            }

        # 2. лучшая модель по наименьшей MAE на 2024 годе
        best_name = None
        best_mae = None
        for name in MODELS:
            mae = mean_absolute_error(validation[target],
                                      results[name]["validation"])
            results[name]["mae_valid"] = mae
            if best_mae is None or mae < best_mae:
                best_name, best_mae = name, mae

        # 3. итоговые метрики на 2025+, vs_naive = MAE модели / MAE наивной
        fact = test[target]
        naive_mae = mean_absolute_error(fact, results["naive"]["test"])
        for name in MODELS:
            prediction = results[name]["test"]
            mae = mean_absolute_error(fact, prediction)
            mape = mean_absolute_percentage_error(fact, prediction) * 100
            metrics_rows.append({
                "run_id": run_id, "target": target_name, "model_name": name,
                "mae_valid": results[name]["mae_valid"], "mae_test": mae,
                "mape_test": mape, "r2_test": r2_score(fact, prediction),
                "vs_naive": mae / naive_mae, "is_best": name == best_name,
            })

        # 4. прогнозы лучшей модели на 2025+ для графика прогноз и факт
        for i in range(len(test)):
            row = test.iloc[i]
            target_date = row["candle_date"] + timedelta(days=1)
            forecast_rows.append({
                "run_id": run_id, "target": target_name,
                "target_date": target_date.date(), "model_name": best_name,
                "forecast": float(results[best_name]["test"][i]),
                "fact": float(row[target]), "kind": "проверка",
            })

        # 5. прогноз на завтра: лучшая модель переобучается на всех сутках
        summary[target_name] = {"лучшая модель": best_name}
        if len(last_day) > 0:
            final_model = train_model(best_name, with_target, target)
            value = predict(best_name, final_model, last_day, today)[0]
            tomorrow = last_day["candle_date"].iloc[0] + timedelta(days=1)
            forecast_rows.append({
                "run_id": run_id, "target": target_name,
                "target_date": tomorrow.date(), "model_name": best_name,
                "forecast": float(value), "fact": None, "kind": "на завтра",
            })
            summary[target_name]["прогноз"] = round(float(value), 6)

    # запись результатов, прошлые запуски остаются как история прогнозов
    with engine.begin() as conn:
        for table in ["mart.model_metrics", "mart.forecasts"]:
            run_sql(conn, f"DELETE FROM {table} WHERE run_id = :run_id",
                    {"run_id": run_id})
        pd.DataFrame(metrics_rows).to_sql("model_metrics", conn,
                                          schema="mart", if_exists="append",
                                          index=False)
        pd.DataFrame(forecast_rows).to_sql("forecasts", conn, schema="mart",
                                           if_exists="append", index=False)

    summary["обучение"] = len(train)
    summary["выбор модели"] = len(validation)
    summary["проверка"] = len(test)
    return summary


if __name__ == "__main__":
    engine = connect()
    create_tables(engine)
    print(run_models(engine, run_id=new_run_id()))

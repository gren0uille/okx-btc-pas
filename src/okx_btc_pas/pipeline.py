# конвейер: шаги 1–6 по порядку, итог в meta.pipeline_runs
# один запуск: python -m okx_btc_pas.pipeline
# каждый день: python -m okx_btc_pas.pipeline daily

import json
import sys
import time
from datetime import timedelta

from .db import connect, create_tables, new_run_id, now, run_sql
from .step1_load import load_all_sources
from .step2_clean import build_clean
from .step3_mart import build_mart
from .step4_quality import run_quality_checks
from .step5_model import run_models
from .step6_metadata import update_metadata

# OKX закрывает сутки в 00:00 UTC, полчаса запаса на публикацию
RUN_AT_HOUR = 0
RUN_AT_MINUTE = 30


def run_pipeline(engine, session=None):
    run_id = new_run_id()
    started = now()
    steps = {}
    status, error = "успешно", None

    try:
        create_tables(engine)
        steps["1 загрузка"] = load_all_sources(engine, run_id, session)
        steps["2 clean"] = build_clean(engine, run_id)
        steps["3 витрина"] = build_mart(engine)

        quality = run_quality_checks(engine, run_id)
        critical = quality["критичных ошибок"]
        steps["4 проверки"] = {"проверок": quality["проверок"],
                               "критичных ошибок": critical}

        if critical > 0:
            status = "остановлен проверкой качества"
        else:
            steps["5 модели"] = run_models(engine, run_id)

        steps["6 метаданные"] = update_metadata(engine)
    except Exception as exc:
        status = "ошибка"
        error = f"{type(exc).__name__}: {exc}"[:1000]

    with engine.begin() as conn:
        run_sql(conn, """
            INSERT INTO meta.pipeline_runs
                (run_id, started_at, finished_at, status, details,
                 error_message)
            VALUES
                (:run_id, :started_at, :finished_at, :status, :details,
                 :error)
        """, {"run_id": run_id, "started_at": started, "finished_at": now(),
              "status": status, "error": error,
              "details": json.dumps(steps, ensure_ascii=False, default=str)})

    return {"run_id": run_id, "статус": status, "шаги": steps, "ошибка": error}


# сколько секунд ждать до ближайшего времени HH:MM по UTC
def seconds_until(hour, minute):
    current = now()
    next_run = current.replace(hour=hour, minute=minute,
                               second=0, microsecond=0)
    if next_run <= current:
        next_run = next_run + timedelta(days=1)
    return (next_run - current).total_seconds()


if __name__ == "__main__":
    engine = connect()
    if len(sys.argv) == 1:
        result = run_pipeline(engine)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        # первый запуск сразу, дальше каждый день в RUN_AT по UTC
        while True:
            result = run_pipeline(engine)
            print(result["run_id"], result["статус"], result["ошибка"] or "",
                  flush=True)
            wait = seconds_until(RUN_AT_HOUR, RUN_AT_MINUTE)
            print(f"следующий запуск через {wait / 3600:.1f} ч", flush=True)
            time.sleep(wait)

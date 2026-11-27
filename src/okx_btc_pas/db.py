# общее для всех шагов: подключение к базе, таблицы, миграции, запросы
# слои хранения это схемы базы: raw, clean, mart, hist, meta

import os
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

LAYERS = ["raw", "clean", "mart", "hist", "meta"]
SCHEMA_FILE = Path(__file__).parent / "schema.sql"

# изменения уже созданных таблиц, каждое применяется один раз
# и записывается в meta.schema_version
MIGRATIONS = [
    (
        1,
        "Журнал загрузок: число исправленных источником строк",
        "ALTER TABLE meta.load_log "
        "ADD COLUMN rows_updated INTEGER NOT NULL DEFAULT 0",
    ),
]


def connect():
    return create_engine(os.environ["DATABASE_URL"])


def now():
    return datetime.now(timezone.utc)


# номер запуска: время старта, по нему связаны записи всех журналов
def new_run_id():
    return now().strftime("%Y%m%dT%H%M%SZ")


# дата из базы приходит как date (PostgreSQL) или строкой (SQLite в тестах)
def to_date(value):
    if value is None:
        return None
    return date.fromisoformat(str(value)[:10])


def run_sql(conn, sql, params=None):
    return conn.execute(text(sql), params or {})


def read_value(conn, sql, params=None):
    return conn.execute(text(sql), params or {}).scalar()


def read_table(conn, sql, params=None):
    return pd.read_sql(text(sql), conn, params=params)


def create_tables(engine):
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            for layer in LAYERS:
                run_sql(conn, f"CREATE SCHEMA IF NOT EXISTS {layer}")
        for command in SCHEMA_FILE.read_text(encoding="utf-8").split(";"):
            if command.strip():
                run_sql(conn, command)
    apply_migrations(engine)


def apply_migrations(engine):
    with engine.begin() as conn:
        applied = read_table(conn, "SELECT version FROM meta.schema_version")
        for version, description, sql in MIGRATIONS:
            if version in applied["version"].tolist():
                continue
            run_sql(conn, sql)
            run_sql(conn, """
                INSERT INTO meta.schema_version
                    (version, description, applied_at)
                VALUES (:version, :description, :applied_at)
            """, {"version": version, "description": description,
                  "applied_at": now()})


# запись одной проверки качества в meta.quality_log (шаги 2 и 4)
def save_check(conn, run_id, table_name, check_name, check_type,
               passed, severity, details):
    run_sql(conn, """
        INSERT INTO meta.quality_log
            (run_id, checked_at, table_name, check_name, check_type,
             passed, severity, details)
        VALUES
            (:run_id, :checked_at, :table_name, :check_name, :check_type,
             :passed, :severity, :details)
    """, {
        "run_id": run_id, "checked_at": now(), "table_name": table_name,
        "check_name": check_name, "check_type": check_type,
        "passed": bool(passed), "severity": severity, "details": details,
    })

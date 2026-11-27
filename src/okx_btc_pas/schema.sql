-- все таблицы всех слоёв, выполняется при каждом запуске (IF NOT EXISTS)
-- файл делится на команды по точке с запятой, в комментариях её не ставить


-- raw: данные источников текстом, как пришли

CREATE TABLE IF NOT EXISTS raw.okx_candles (
    candle_date   DATE PRIMARY KEY,           -- сутки UTC
    open          TEXT,
    high          TEXT,
    low           TEXT,
    close         TEXT,
    volume_btc    TEXT,                       -- поле vol: объём в BTC
    turnover_usdt TEXT,                       -- поле volCcyQuote, USDT
    loaded_at     TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS raw.cbr_usd_rub (
    rate_date DATE PRIMARY KEY,               -- дата, с которой действует курс
    nominal   TEXT,                           -- за сколько долларов курс
    value     TEXT,                           -- курс с запятой, как в XML
    loaded_at TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS raw.fear_greed (
    index_date     DATE PRIMARY KEY,
    value          TEXT,                      -- от 0 (страх) до 100 (жадность)
    classification TEXT,                      -- словесная оценка от источника
    loaded_at      TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS raw.fed_rate (
    rate_date DATE PRIMARY KEY,
    value     TEXT,                           -- ставка, % годовых
    loaded_at TIMESTAMP WITH TIME ZONE NOT NULL
);


-- hist: версии значений индекса и ставки ФРС,
-- старая версия закрывается через valid_to

CREATE TABLE IF NOT EXISTS hist.factor_versions (
    factor      TEXT NOT NULL,                -- fear_greed или fed_rate
    factor_date DATE NOT NULL,
    version     INTEGER NOT NULL,             -- 1, 2, 3 ...
    value       TEXT,
    valid_from  TIMESTAMP WITH TIME ZONE NOT NULL,
    valid_to    TIMESTAMP WITH TIME ZONE,     -- пусто у действующей версии
    is_current  BOOLEAN NOT NULL,
    run_id      TEXT,
    PRIMARY KEY (factor, factor_date, version)
);


-- clean: проверенные данные в числах

CREATE TABLE IF NOT EXISTS clean.okx_candles (
    candle_date DATE PRIMARY KEY,
    open        DOUBLE PRECISION NOT NULL,
    high        DOUBLE PRECISION NOT NULL,
    low         DOUBLE PRECISION NOT NULL,
    close       DOUBLE PRECISION NOT NULL,
    volume_btc  DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.cbr_usd_rub (
    rate_date DATE PRIMARY KEY,
    usd_rub   DOUBLE PRECISION NOT NULL       -- рублей за 1 доллар
);

CREATE TABLE IF NOT EXISTS clean.fear_greed (
    index_date     DATE PRIMARY KEY,
    value          INTEGER NOT NULL,
    classification TEXT
);

CREATE TABLE IF NOT EXISTS clean.fed_rate (
    rate_date DATE PRIMARY KEY,
    rate_pct  DOUBLE PRECISION NOT NULL
);


-- mart: витрина, одна строка на сутки d, цели target_* из суток d+1

CREATE TABLE IF NOT EXISTS mart.daily_market_mart (
    candle_date        DATE PRIMARY KEY,

    -- значения суток d
    volume_btc         DOUBLE PRECISION NOT NULL,
    volatility         DOUBLE PRECISION NOT NULL,   -- волатильность Паркинсона
    close              DOUBLE PRECISION NOT NULL,
    log_return         DOUBLE PRECISION,            -- ln(close d / close d-1)
    day_of_week        INTEGER NOT NULL,            -- 0 = понедельник
    month              INTEGER NOT NULL,

    -- прошлые значения и средние (окна заканчиваются днём d-1)
    volume_lag_1       DOUBLE PRECISION,
    volume_lag_7       DOUBLE PRECISION,
    volume_mean_7      DOUBLE PRECISION,
    volume_mean_30     DOUBLE PRECISION,
    volatility_lag_1   DOUBLE PRECISION,
    volatility_lag_7   DOUBLE PRECISION,
    volatility_mean_7  DOUBLE PRECISION,
    volatility_mean_30 DOUBLE PRECISION,

    -- внешние факторы, уже опубликованные к концу суток d
    usd_rub            DOUBLE PRECISION,
    fear_greed         DOUBLE PRECISION,
    fed_rate           DOUBLE PRECISION,

    -- сутки d+1: день недели известен заранее, объём и волатильность это цели
    target_day_of_week INTEGER NOT NULL,
    target_volume      DOUBLE PRECISION,
    target_volatility  DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS mart.model_metrics (
    run_id      TEXT NOT NULL,
    target      TEXT NOT NULL,                -- volume или volatility
    model_name  TEXT NOT NULL,                -- naive, ridge, boosting
    mae_valid   DOUBLE PRECISION,             -- ошибка на 2024, выбор модели
    mae_test    DOUBLE PRECISION,             -- ошибка на 2025+, итог
    mape_test   DOUBLE PRECISION,             -- средняя ошибка в процентах
    r2_test     DOUBLE PRECISION,
    vs_naive    DOUBLE PRECISION,             -- mae_test / mae наивной
    is_best     BOOLEAN NOT NULL,
    PRIMARY KEY (run_id, target, model_name)
);

CREATE TABLE IF NOT EXISTS mart.forecasts (
    run_id      TEXT NOT NULL,
    target      TEXT NOT NULL,
    target_date DATE NOT NULL,                -- на какие сутки прогноз
    model_name  TEXT NOT NULL,
    forecast    DOUBLE PRECISION NOT NULL,
    fact        DOUBLE PRECISION,             -- пусто, пока сутки не наступили
    kind        TEXT NOT NULL,                -- 'проверка' или 'на завтра'
    PRIMARY KEY (run_id, target, target_date)
);


-- meta: журналы, каталог данных и происхождение показателей

CREATE TABLE IF NOT EXISTS meta.schema_version (
    version     INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at  TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE TABLE IF NOT EXISTS meta.load_log (
    run_id        TEXT,
    source        TEXT NOT NULL,
    started_at    TIMESTAMP WITH TIME ZONE NOT NULL,
    status        TEXT NOT NULL,              -- 'успешно' или 'ошибка'
    rows_received INTEGER NOT NULL,
    rows_added    INTEGER NOT NULL,
    last_date     DATE,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS meta.quality_log (
    run_id     TEXT,
    checked_at TIMESTAMP WITH TIME ZONE NOT NULL,
    table_name TEXT NOT NULL,
    check_name TEXT NOT NULL,
    check_type TEXT NOT NULL,                 -- полнота, уникальность и т.д.
    passed     BOOLEAN NOT NULL,
    severity   TEXT NOT NULL,                 -- критично или предупреждение
    details    TEXT
);

CREATE TABLE IF NOT EXISTS meta.pipeline_runs (
    run_id        TEXT PRIMARY KEY,
    started_at    TIMESTAMP WITH TIME ZONE NOT NULL,
    finished_at   TIMESTAMP WITH TIME ZONE,
    status        TEXT NOT NULL,
    details       TEXT,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS meta.sources (
    source      TEXT PRIMARY KEY,             -- код в системе: okx, cbr ...
    title       TEXT NOT NULL,                -- название для дашборда
    data_format TEXT NOT NULL,                -- JSON, XML или CSV
    external_id TEXT NOT NULL,                -- код у источника: BTC-USDT ...
    raw_table   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta.datasets (
    dataset     TEXT PRIMARY KEY,
    layer       TEXT NOT NULL,
    description TEXT NOT NULL,
    updated_by  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta.lineage (
    indicator   TEXT NOT NULL,                -- например «Объём торгов»
    step_no     INTEGER NOT NULL,
    stage       TEXT NOT NULL,                -- от «Источник» до «Дашборд»
    object_name TEXT NOT NULL,                -- таблица, поле или график
    description TEXT NOT NULL,
    PRIMARY KEY (indicator, step_no)
);

-- представления для дашбордов Superset, над каждым вопрос пользователя
-- файл делится на команды по точке с запятой, в комментариях её не ставить


-- предметный дашборд

-- что ожидать завтра и насколько это необычно
DROP VIEW IF EXISTS mart.v_tomorrow;
CREATE VIEW mart.v_tomorrow AS
WITH last_run AS (
    SELECT max(run_id) AS run_id FROM mart.forecasts
    WHERE kind = 'на завтра'
),
last_30_days AS (
    SELECT avg(volume_btc) AS volume, avg(volatility) AS volatility
    FROM (SELECT volume_btc, volatility FROM mart.daily_market_mart
          ORDER BY candle_date DESC LIMIT 30) AS t
),
tomorrow AS (
    SELECT f.target_date,
           max(CASE WHEN f.target = 'volume'
                    THEN f.forecast END) AS volume,
           max(CASE WHEN f.target = 'volatility'
                    THEN f.forecast END) AS volatility
    FROM mart.forecasts f JOIN last_run r ON f.run_id = r.run_id
    WHERE f.kind = 'на завтра'
    GROUP BY f.target_date
)
SELECT t.target_date AS forecast_date,
       round(t.volume::numeric, 0) AS volume_btc,
       round((t.volume / a.volume - 1)::numeric, 3) AS volume_vs_30d,
       round(t.volatility::numeric, 4) AS volatility,
       round((t.volatility / a.volatility - 1)::numeric, 3)
           AS volatility_vs_30d
FROM tomorrow t CROSS JOIN last_30_days a;


-- насколько прогноз совпадал с фактом (2025 и позже, лучшая модель)
DROP VIEW IF EXISTS mart.v_forecast_check;
CREATE VIEW mart.v_forecast_check AS
WITH last_run AS (
    SELECT max(run_id) AS run_id FROM mart.forecasts
    WHERE kind = 'проверка'
),
wide AS (
    SELECT f.target_date,
           max(CASE WHEN f.target = 'volume'
                    THEN f.forecast END) AS volume_forecast,
           max(CASE WHEN f.target = 'volume'
                    THEN f.fact END) AS volume_fact,
           max(CASE WHEN f.target = 'volatility'
                    THEN f.forecast END) AS volatility_forecast,
           max(CASE WHEN f.target = 'volatility'
                    THEN f.fact END) AS volatility_fact
    FROM mart.forecasts f JOIN last_run r ON f.run_id = r.run_id
    WHERE f.kind = 'проверка'
    GROUP BY f.target_date
)
SELECT target_date AS day,
       round(volume_forecast::numeric, 0) AS volume_forecast,
       round(volume_fact::numeric, 0) AS volume_fact,
       round(volatility_forecast::numeric, 4) AS volatility_forecast,
       round(volatility_fact::numeric, 4) AS volatility_fact
FROM wide;


-- насколько можно доверять модели и лучше ли она простого правила
-- числа сразу текстом по-русски: 2 412 BTC, 0,73 %, 35,5 %
DROP VIEW IF EXISTS mart.v_model_quality;
CREATE VIEW mart.v_model_quality AS
SELECT CASE m.target WHEN 'volume' THEN 'Объём'
                     ELSE 'Волатильность' END AS indicator,
       CASE m.model_name
            WHEN 'naive' THEN 'Завтра как сегодня (базовая)'
            WHEN 'ridge' THEN 'Линейная регрессия (ridge)'
            ELSE 'Градиентный бустинг' END AS model,
       CASE WHEN m.is_best THEN 'да' ELSE '' END AS is_best,
       CASE m.target
            WHEN 'volume'
            THEN replace(to_char(round(m.mae_test), 'FM999,999'), ',', ' ')
                 || ' BTC'
            ELSE replace(to_char(100 * m.mae_test, 'FM0.00'), '.', ',')
                 || ' %' END AS mae,
       replace(to_char(m.mape_test, 'FM990.0'), '.', ',') || ' %' AS mape,
       replace(to_char(m.r2_test, 'FM0.00'), '.', ',') AS r2,
       CASE WHEN m.model_name = 'naive' THEN 'база'
            WHEN m.vs_naive < 1
            THEN 'меньше на ' || round(100 * (1 - m.vs_naive)) || ' %'
            ELSE 'больше на ' || round(100 * (m.vs_naive - 1)) || ' %'
            END AS vs_naive
FROM mart.model_metrics m
WHERE m.run_id = (SELECT max(run_id) FROM mart.model_metrics)
ORDER BY m.target DESC,
         CASE m.model_name WHEN 'naive' THEN 1 WHEN 'ridge' THEN 2 ELSE 3 END;


-- как менялся рынок и в какие дни недели торгуют больше
DROP VIEW IF EXISTS mart.v_market;
CREATE VIEW mart.v_market AS
SELECT candle_date AS day,
       extract(year FROM candle_date)::int AS year,
       CASE day_of_week
            WHEN 0 THEN '1 Пн' WHEN 1 THEN '2 Вт' WHEN 2 THEN '3 Ср'
            WHEN 3 THEN '4 Чт' WHEN 4 THEN '5 Пт' WHEN 5 THEN '6 Сб'
            ELSE '7 Вс' END AS weekday,
       round(volume_btc::numeric, 0) AS volume_btc,
       round((avg(volume_btc) OVER last_30)::numeric, 0) AS volume_mean_30d,
       round(volatility::numeric, 4) AS volatility,
       round((avg(volatility) OVER last_30)::numeric, 4)
           AS volatility_mean_30d,
       round(close::numeric, 0) AS close_usdt,
       usd_rub,
       fear_greed,
       fed_rate
FROM mart.daily_market_mart
WINDOW last_30 AS (ORDER BY candle_date
                   ROWS BETWEEN 29 PRECEDING AND CURRENT ROW);


-- операционный дашборд

-- все ли источники загружаются вовремя
DROP VIEW IF EXISTS meta.v_sources;
CREATE VIEW meta.v_sources AS
WITH last_load AS (
    SELECT source, max(started_at) AS started_at
    FROM meta.load_log GROUP BY source
)
SELECT s.title AS source,
       l.status,
       to_char(l.started_at, 'DD.MM.YYYY HH24:MI') AS loaded_at,
       l.rows_added,
       l.rows_updated,
       to_char(l.last_date, 'DD.MM.YYYY') AS data_until,
       current_date - 1 - l.last_date AS days_behind,
       coalesce(l.error_message, '') AS error
FROM meta.load_log l
JOIN last_load x ON x.source = l.source AND x.started_at = l.started_at
JOIN meta.sources s ON s.source = l.source;


-- прошли ли проверки качества в последнем запуске
DROP VIEW IF EXISTS meta.v_quality_last;
CREATE VIEW meta.v_quality_last AS
SELECT CASE WHEN passed THEN 'пройдена' ELSE 'НЕ ПРОЙДЕНА' END AS result,
       check_type,
       check_name,
       table_name,
       severity,
       details
FROM meta.quality_log
WHERE run_id = (SELECT max(run_id) FROM meta.pipeline_runs);


-- отрабатывает ли конвейер каждый день
DROP VIEW IF EXISTS meta.v_runs;
CREATE VIEW meta.v_runs AS
SELECT to_char(started_at, 'DD.MM.YYYY HH24:MI') AS run,
       started_at,
       status,
       round(extract(epoch FROM finished_at - started_at)::numeric, 0)
           AS duration_sec,
       coalesce(error_message, '') AS error
FROM meta.pipeline_runs;


-- исправляли ли источники уже загруженные значения
DROP VIEW IF EXISTS meta.v_revisions;
CREATE VIEW meta.v_revisions AS
SELECT CASE factor WHEN 'fear_greed' THEN 'Индекс страха и жадности'
                   ELSE 'Ставка ФРС' END AS factor,
       count(DISTINCT factor_date) AS dates_total,
       count(DISTINCT CASE WHEN version > 1 THEN factor_date END)
           AS dates_revised
FROM hist.factor_versions
GROUP BY factor;


-- откуда берётся показатель на дашборде
DROP VIEW IF EXISTS meta.v_lineage;
CREATE VIEW meta.v_lineage AS
SELECT indicator, step_no, stage, object_name, description
FROM meta.lineage

-- 01_staging.sql | DuckDB
-- Load the raw files and make events comparable across devices and app versions.
-- Grain of stg_events: one row per tracked client event (event_id).

CREATE OR REPLACE TABLE raw_events AS
SELECT * FROM read_csv('data/raw/events.csv', header = true, all_varchar = true, nullstr = '');

CREATE OR REPLACE TABLE raw_orders AS
SELECT * FROM read_csv('data/raw/orders.csv', header = true, all_varchar = true, nullstr = '');

CREATE OR REPLACE TABLE stg_users AS
SELECT user_id, region
FROM read_csv('data/raw/users.csv', header = true, all_varchar = true);

CREATE OR REPLACE TABLE stg_events AS
WITH typed AS (
    SELECT
        event_id,
        user_id,
        session_id,
        -- App v6.0.0 renamed checkout_start to begin_checkout. Without this mapping,
        -- those shoppers vanish from the checkout step and the funnel is not comparable.
        CASE event_name WHEN 'begin_checkout' THEN 'checkout_start' ELSE event_name END AS event_name,
        event_name                                  AS event_name_raw,
        CAST(event_timestamp AS TIMESTAMP)          AS event_ts_utc,
        -- Raw timestamps are UTC; the business reports in US Eastern.
        CAST(event_timestamp AS TIMESTAMP) AT TIME ZONE 'UTC' AT TIME ZONE 'America/New_York' AS event_ts_et,
        lower(trim(device))                         AS device,
        platform,
        app_version,
        CASE WHEN app_version LIKE 'web%' THEN 'Web'
             WHEN app_version LIKE '6.%'  THEN 'v6 (redesign)'
             ELSE 'v5 (legacy)' END                 AS version_group,
        product_id,
        order_id,
        payment_method,
        error_code
    FROM raw_events
)
SELECT *
FROM typed
WHERE user_id IS NOT NULL                -- no tracking consent: cannot be followed across steps
  AND user_id NOT LIKE 'QA-%'            -- internal test accounts
QUALIFY row_number() OVER (PARTITION BY event_id ORDER BY event_ts_utc) = 1;  -- client retries

CREATE OR REPLACE TABLE stg_orders AS
SELECT
    order_id,
    user_id,
    CAST(order_date AS TIMESTAMP)  AS order_ts_utc,
    status,
    CAST(amount AS DECIMAL(10, 2)) AS amount_usd
FROM raw_orders
WHERE user_id IS NULL OR user_id NOT LIKE 'QA-%';

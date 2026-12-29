-- 04_quality_checks.sql | DuckDB
-- What was wrong in the raw data, and how much it would have moved the answer.

CREATE OR REPLACE VIEW data_quality_log AS
SELECT * FROM (
    SELECT 1 AS n, 'Repeated event_id (client retries)' AS issue,
           (SELECT count(*) - count(DISTINCT event_id) FROM raw_events) AS raw_rows, 'Keep one row per event_id' AS treatment
    UNION ALL SELECT 2, 'Events with no user_id (no tracking consent)',
           (SELECT count(*) FROM raw_events WHERE user_id IS NULL), 'Excluded: cannot be followed across steps'
    UNION ALL SELECT 3, 'Internal QA events',
           (SELECT count(*) FROM raw_events WHERE user_id LIKE 'QA-%'), 'Excluded'
    UNION ALL SELECT 4, 'Checkout event renamed to begin_checkout in v6.0.0',
           (SELECT count(*) FROM raw_events WHERE event_name = 'begin_checkout'), 'Mapped to checkout_start'
    UNION ALL SELECT 5, 'Inconsistent device labels',
           (SELECT count(*) FROM raw_events WHERE device NOT IN ('mobile', 'desktop')), 'Trimmed and lower-cased'
    UNION ALL SELECT 6, 'Orders with more than one payment_success event',
           (SELECT count(*) FROM (SELECT order_id FROM stg_events WHERE event_name = 'payment_success'
                                  GROUP BY order_id HAVING count(*) > 1)), 'Users counted once'
    UNION ALL SELECT 7, 'Payment errors logged without a code',
           (SELECT count(*) FROM stg_events WHERE event_name = 'payment_error' AND error_code IS NULL), 'Shown as not_logged'
) ORDER BY n;

-- Cost of skipping each rule, for the after-release window
CREATE OR REPLACE VIEW definition_sensitivity AS
WITH naive AS (   -- distinct users per event name, UTC dates, no mapping, no ordering
    SELECT count(DISTINCT user_id) FILTER (event_name = 'product_view')    AS viewers,
           count(DISTINCT user_id) FILTER (event_name = 'add_to_cart')     AS carts,
           count(DISTINCT user_id) FILTER (event_name = 'checkout_start')  AS checkouts,
           count(DISTINCT user_id) FILTER (event_name = 'payment_success') AS buyers
    FROM raw_events
    WHERE CAST(event_timestamp AS TIMESTAMP) >= '2026-09-28' AND CAST(event_timestamp AS TIMESTAMP) < '2026-10-26'
),
no_alias AS (
    SELECT sum(viewed) AS viewers, sum(added_to_cart) AS carts,
           count(*) FILTER (started_checkout = 1 AND app_version <> '6.0.0') AS checkouts, sum(purchased) AS buyers
    FROM funnel_users WHERE period = 'After release'
),
any_time AS (     -- no 7-day limit on the purchase
    SELECT count(DISTINCT f.user_id) AS buyers
    FROM funnel_users f JOIN stg_events e
      ON e.user_id = f.user_id AND e.event_name = 'payment_success' AND e.event_ts_et >= '2026-09-28'
    WHERE f.period = 'After release' AND f.submitted_payment = 1
),
final AS (
    SELECT sum(viewed) AS viewers, sum(added_to_cart) AS carts, sum(started_checkout) AS checkouts,
           sum(purchased) AS buyers,
           sum(purchased) FILTER (order_status <> 'cancelled') AS buyers_not_cancelled
    FROM funnel_users WHERE period = 'After release'
)
SELECT 1 AS n, 'Final definition' AS definition, viewers, carts, checkouts, buyers FROM final
UNION ALL SELECT 2, 'Naive count of distinct users per raw event', viewers, carts, checkouts, buyers FROM naive
UNION ALL SELECT 3, 'Final, without mapping begin_checkout', viewers, carts, checkouts, buyers FROM no_alias
UNION ALL SELECT 4, 'Final, no 7-day limit on purchase', f.viewers, f.carts, f.checkouts, a.buyers FROM final f, any_time a
UNION ALL SELECT 5, 'Final, minus orders later cancelled', viewers, carts, checkouts, buyers_not_cancelled FROM final
ORDER BY n;

-- Every tracked purchase should exist in the order system, and the reverse.
CREATE OR REPLACE VIEW order_reconciliation AS
WITH ev AS (SELECT DISTINCT order_id FROM raw_events
            WHERE event_name = 'payment_success' AND (user_id IS NULL OR user_id NOT LIKE 'QA-%'))
SELECT (SELECT count(*) FROM ev)                                             AS orders_in_events,
       (SELECT count(*) FROM stg_orders)                                     AS orders_in_order_system,
       (SELECT count(*) FROM ev ANTI JOIN stg_orders USING (order_id))       AS in_events_only,
       (SELECT count(*) FROM stg_orders ANTI JOIN ev USING (order_id))       AS in_order_system_only;

-- Are the steps recorded on every platform and app version? A zero is a tracking gap.
CREATE OR REPLACE VIEW event_coverage AS
SELECT app_version,
       count(*) FILTER (event_name_raw = 'product_view')       AS product_view,
       count(*) FILTER (event_name_raw = 'add_to_cart')        AS add_to_cart,
       count(*) FILTER (event_name_raw = 'checkout_start')     AS checkout_start,
       count(*) FILTER (event_name_raw = 'begin_checkout')     AS begin_checkout,
       count(*) FILTER (event_name_raw = 'shipping_submitted') AS shipping_submitted,
       count(*) FILTER (event_name_raw = 'payment_submitted')  AS payment_submitted,
       count(*) FILTER (event_name_raw = 'payment_error')      AS payment_error,
       count(*) FILTER (event_name_raw = 'payment_success')    AS payment_success
FROM stg_events GROUP BY app_version ORDER BY app_version;

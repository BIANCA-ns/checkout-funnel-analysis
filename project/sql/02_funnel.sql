-- 02_funnel.sql | DuckDB
-- Closed, ordered funnel. Grain of funnel_users: one row per user per period.
--   Entry      = first product_view inside the period (US Eastern dates).
--   Conversion = every later step must follow the previous one, within 7 days of entry.
--   Segment    = device / platform / app version of the entry event.

CREATE OR REPLACE TABLE periods AS
SELECT * FROM (VALUES
    ('Before release', TIMESTAMP '2026-08-31', TIMESTAMP '2026-09-28'),
    ('After release',  TIMESTAMP '2026-09-28', TIMESTAMP '2026-10-26')
) AS t(period, start_et, end_et);

CREATE OR REPLACE TABLE funnel_users AS
WITH entry AS (
    SELECT p.period, e.user_id, e.event_ts_utc AS view_ts, e.event_ts_et AS view_ts_et,
           e.device, e.platform, e.app_version, e.version_group
    FROM stg_events e
    JOIN periods p ON e.event_ts_et >= p.start_et AND e.event_ts_et < p.end_et
    WHERE e.event_name = 'product_view'
    QUALIFY row_number() OVER (PARTITION BY p.period, e.user_id ORDER BY e.event_ts_utc, e.event_id) = 1
),
cart AS (
    SELECT n.period, n.user_id, min(e.event_ts_utc) AS ts
    FROM entry n JOIN stg_events e
      ON e.user_id = n.user_id AND e.event_name = 'add_to_cart'
     AND e.event_ts_utc >= n.view_ts AND e.event_ts_utc < n.view_ts + INTERVAL 7 DAY
    GROUP BY ALL
),
checkout AS (
    SELECT n.period, n.user_id, min(e.event_ts_utc) AS ts
    FROM entry n JOIN cart c USING (period, user_id) JOIN stg_events e
      ON e.user_id = n.user_id AND e.event_name = 'checkout_start'
     AND e.event_ts_utc >= c.ts AND e.event_ts_utc < n.view_ts + INTERVAL 7 DAY
    GROUP BY ALL
),
shipping AS (
    SELECT n.period, n.user_id, min(e.event_ts_utc) AS ts
    FROM entry n JOIN checkout c USING (period, user_id) JOIN stg_events e
      ON e.user_id = n.user_id AND e.event_name = 'shipping_submitted'
     AND e.event_ts_utc >= c.ts AND e.event_ts_utc < n.view_ts + INTERVAL 7 DAY
    GROUP BY ALL
),
payment AS (
    SELECT n.period, n.user_id, min(e.event_ts_utc) AS ts,
           arg_min(e.payment_method, e.event_ts_utc) AS first_payment_method
    FROM entry n JOIN shipping c USING (period, user_id) JOIN stg_events e
      ON e.user_id = n.user_id AND e.event_name = 'payment_submitted'
     AND e.event_ts_utc >= c.ts AND e.event_ts_utc < n.view_ts + INTERVAL 7 DAY
    GROUP BY ALL
),
purchase AS (
    SELECT n.period, n.user_id, min(e.event_ts_utc) AS ts, arg_min(e.order_id, e.event_ts_utc) AS order_id
    FROM entry n JOIN payment c USING (period, user_id) JOIN stg_events e
      ON e.user_id = n.user_id AND e.event_name = 'payment_success'
     AND e.event_ts_utc >= c.ts AND e.event_ts_utc < n.view_ts + INTERVAL 7 DAY
    GROUP BY ALL
),
errors AS (
    SELECT n.period, n.user_id,
           arg_min(coalesce(e.error_code, 'not_logged'), e.event_ts_utc) AS first_error_code
    FROM entry n JOIN payment c USING (period, user_id) JOIN stg_events e
      ON e.user_id = n.user_id AND e.event_name = 'payment_error'
     AND e.event_ts_utc >= c.ts AND e.event_ts_utc < n.view_ts + INTERVAL 7 DAY
    GROUP BY ALL
)
SELECT
    n.period,
    n.user_id,
    CAST(date_trunc('week', n.view_ts_et) AS DATE) AS entry_week,
    n.device, n.platform, n.app_version, n.version_group,
    u.region,
    pay.first_payment_method,
    1                                    AS viewed,
    CAST(cart.ts     IS NOT NULL AS INT) AS added_to_cart,
    CAST(checkout.ts IS NOT NULL AS INT) AS started_checkout,
    CAST(shipping.ts IS NOT NULL AS INT) AS submitted_shipping,
    CAST(pay.ts      IS NOT NULL AS INT) AS submitted_payment,
    CAST(purchase.ts IS NOT NULL AS INT) AS purchased,
    CAST(errors.user_id IS NOT NULL AS INT) AS had_payment_error,
    errors.first_error_code,
    purchase.order_id,
    o.status     AS order_status,
    o.amount_usd AS order_amount_usd
FROM entry n
LEFT JOIN stg_users u USING (user_id)
LEFT JOIN cart     USING (period, user_id)
LEFT JOIN checkout USING (period, user_id)
LEFT JOIN shipping USING (period, user_id)
LEFT JOIN payment pay USING (period, user_id)
LEFT JOIN purchase USING (period, user_id)
LEFT JOIN errors   USING (period, user_id)
LEFT JOIN stg_orders o ON o.order_id = purchase.order_id;

-- Result: conversion by device (the four reference steps plus two checkout sub-steps)
CREATE OR REPLACE VIEW conversion_by_device AS
SELECT
    period,
    coalesce(device, 'all')  AS device,
    sum(viewed)              AS viewers,
    sum(added_to_cart)       AS carts,
    sum(started_checkout)    AS checkouts,
    sum(submitted_shipping)  AS shipping_submitted,
    sum(submitted_payment)   AS payment_submitted,
    sum(purchased)           AS buyers,
    round(100.0 * sum(added_to_cart)    / sum(viewed), 2)           AS view_to_cart_pct,
    round(100.0 * sum(started_checkout) / sum(added_to_cart), 2)    AS cart_to_checkout_pct,
    round(100.0 * sum(purchased)        / sum(started_checkout), 2) AS checkout_to_purchase_pct,
    round(100.0 * sum(purchased)        / sum(viewed), 2)           AS total_conversion_pct
FROM funnel_users
GROUP BY period, GROUPING SETS ((device), ())
ORDER BY period, device;

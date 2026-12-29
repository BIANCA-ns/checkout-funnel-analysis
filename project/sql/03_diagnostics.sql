-- 03_diagnostics.sql | DuckDB
-- Where is the mobile gap, and which segment carries it?

-- Q1. How much of the desktop-mobile gap comes from each step?
-- Total conversion is a product of step rates, so logs split the gap exactly.
CREATE OR REPLACE VIEW gap_by_step AS
WITH r AS (
    SELECT device,
           sum(added_to_cart) / sum(viewed)              AS s1,
           sum(started_checkout) / sum(added_to_cart)    AS s2,
           sum(submitted_shipping) / sum(started_checkout)   AS s3,
           sum(submitted_payment) / sum(submitted_shipping)  AS s4,
           sum(purchased) / sum(submitted_payment)       AS s5,
           sum(purchased) / sum(viewed)                  AS total
    FROM funnel_users WHERE period = 'After release' GROUP BY device
),
steps AS (
    SELECT step_no, step, d.rate AS desktop, m.rate AS mobile, ln(dt.total / mt.total) AS total_log_gap
    FROM (SELECT device, unnest([1,2,3,4,5]) AS step_no,
                 unnest(['View to cart','Cart to checkout','Checkout to shipping',
                         'Shipping to payment','Payment to purchase']) AS step,
                 unnest([s1,s2,s3,s4,s5]) AS rate FROM r) d
    JOIN (SELECT device, unnest([1,2,3,4,5]) AS step_no, unnest([s1,s2,s3,s4,s5]) AS rate FROM r) m USING (step_no)
    JOIN r dt ON dt.device = 'desktop'
    JOIN r mt ON mt.device = 'mobile'
    WHERE d.device = 'desktop' AND m.device = 'mobile'
)
SELECT step_no, step,
       round(100 * desktop, 1) AS desktop_pct,
       round(100 * mobile, 1)  AS mobile_pct,
       round(100 * (desktop - mobile), 1) AS gap_pts,
       round(100 * ln(desktop / mobile) / total_log_gap, 1) AS share_of_total_gap_pct
FROM steps ORDER BY step_no;

-- Q2. Checkout completion by platform and app version
CREATE OR REPLACE VIEW completion_by_version AS
SELECT period, platform, version_group,
       sum(started_checkout)  AS checkouts,
       sum(submitted_payment) AS payment_submitted,
       sum(purchased)         AS buyers,
       round(100.0 * sum(purchased) / sum(started_checkout), 1)  AS checkout_completion_pct,
       round(100.0 * sum(purchased) / sum(submitted_payment), 1) AS payment_success_pct
FROM funnel_users
GROUP BY ALL ORDER BY period DESC, platform, version_group;

-- Q3. Payment success by first method tried
CREATE OR REPLACE VIEW payment_by_method AS
SELECT period, platform, version_group, first_payment_method,
       count(*)               AS payment_submitted,
       sum(purchased)         AS buyers,
       sum(had_payment_error) AS users_with_error,
       round(100.0 * sum(purchased) / count(*), 1)         AS payment_success_pct,
       round(100.0 * sum(had_payment_error) / count(*), 1) AS error_rate_pct
FROM funnel_users WHERE submitted_payment = 1
GROUP BY ALL ORDER BY period DESC, platform, version_group, first_payment_method;

-- Q4. First payment error seen by each shopper
CREATE OR REPLACE VIEW payment_errors AS
SELECT platform, version_group, first_error_code,
       count(*) AS users, count(*) - sum(purchased) AS users_not_recovered
FROM funnel_users WHERE period = 'After release' AND had_payment_error = 1
GROUP BY ALL ORDER BY platform, version_group, users DESC, first_error_code;

-- Q5. Weekly checkout completion, by device
CREATE OR REPLACE VIEW weekly_completion AS
SELECT entry_week, device, sum(started_checkout) AS checkouts, sum(purchased) AS buyers,
       round(100.0 * sum(purchased) / sum(started_checkout), 1) AS checkout_completion_pct
FROM funnel_users GROUP BY ALL ORDER BY entry_week, device;

-- Q6. Region check: is the mobile gap a regional story?
CREATE OR REPLACE VIEW completion_by_region AS
SELECT region, device, sum(started_checkout) AS checkouts, sum(purchased) AS buyers,
       round(100.0 * sum(purchased) / sum(started_checkout), 1) AS checkout_completion_pct
FROM funnel_users WHERE period = 'After release'
GROUP BY ALL ORDER BY region, device;

-- Q7. Scenario: Android v6 wallet shoppers succeed at the rate seen on Android v5.
-- A sizing aid, not a forecast: it assumes the two groups are otherwise alike.
CREATE OR REPLACE VIEW wallet_scenario AS
WITH m AS (
    SELECT version_group, payment_submitted AS tried, buyers
    FROM payment_by_method
    WHERE period = 'After release' AND platform = 'Android' AND first_payment_method = 'wallet'
),
k AS (
    SELECT max(tried)  FILTER (version_group LIKE 'v6%') AS v6_tried,
           max(buyers) FILTER (version_group LIKE 'v6%') AS v6_buyers,
           max(buyers / tried) FILTER (version_group LIKE 'v5%') AS v5_rate
    FROM m
),
t AS (
    SELECT sum(purchased) AS buyers, sum(viewed) FILTER (device = 'mobile') AS mobile_viewers,
           sum(purchased) FILTER (device = 'mobile') AS mobile_buyers, avg(order_amount_usd) AS aov
    FROM funnel_users WHERE period = 'After release'
)
SELECT v6_tried, v6_buyers, round(100 * v5_rate, 1) AS v5_success_pct,
       round(v6_tried * v5_rate - v6_buyers) AS extra_buyers,
       round(100 * (v6_tried * v5_rate - v6_buyers) / buyers, 1) AS extra_buyers_pct_of_total,
       round(aov, 2) AS avg_order_usd,
       round((v6_tried * v5_rate - v6_buyers) * aov, -2) AS extra_revenue_usd_4_weeks,
       round(100.0 * mobile_buyers / mobile_viewers, 1) AS mobile_conversion_now_pct,
       round(100.0 * (mobile_buyers + v6_tried * v5_rate - v6_buyers) / mobile_viewers, 1) AS mobile_conversion_scenario_pct
FROM k, t;

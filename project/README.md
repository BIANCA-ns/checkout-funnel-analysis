# Checkout funnel analysis: where do shoppers drop out?

**SQL (DuckDB) · Tableau · Python for data generation and validation**

Marlowe Vale Beauty, a fictional US cosmetics retailer, released a redesigned app checkout on September 28, 2026. Customers then complained that they could not finish paying. Leadership asked which step loses shoppers, and whether mobile behaves differently from desktop.

**Answer:** mobile shoppers buy less often than desktop shoppers (11.3% against 18.0%), and the payment step holds the largest share of that gap (43%). Within payment, digital wallets on the new Android version stand out: 34 of 111 shoppers succeeded, against 39 of 49 on the old version. The team should investigate that path first. The data shows where the problem sits. It does not prove that the redesign caused it.

![Journey page of the Tableau dashboard](images/tableau-journey.png)

Start with the [one-page summary](SUMMARY.md), open `tableau/checkout_funnel.twbx` in Tableau, or open `../web/index.html` in a browser.

> **All data is synthetic.** The company, shoppers and orders are invented, and the segment pattern above was designed into the data generator. The project demonstrates the method, not a real-world result.

## Results

After release, September 28 to October 25, 2026 (unique shoppers):

| | Viewed product | Added to cart | Started checkout | Purchased | Total conversion |
|---|---:|---:|---:|---:|---:|
| Desktop | 4,000 | 1,280 (32.0%) | 900 (70.3%) | 720 (80.0%) | **18.0%** |
| Mobile | 6,000 | 1,720 (28.7%) | 1,100 (64.0%) | 680 (61.8%) | **11.3%** |
| All | 10,000 | 3,000 (30.0%) | 2,000 (66.7%) | 1,400 (70.0%) | **14.0%** |

Percentages in parentheses are conversion from the step before.

## The dashboard

Each page answers one question, with the chart that suits it. Gold marks shoppers who leave and the biggest problem on the page.

| Page | Question | Chart |
|---|---|---|
| Journey | Where do shoppers leave? | Funnel drawn to scale, from product view to purchase |
| Mobile gap | Why does mobile sell less? | Paired dots for each step, and weekly lines before and after the release |
| Payment | What breaks at payment? | Bars out of 100 for each device and method, and a ranking of wallet errors |

![Mobile gap page](images/tableau-mobile-gap.png)
![Payment page](images/tableau-payment.png)

The browser version is in `images/web-*.png`.

## Scope and definitions

| Item | Definition |
|---|---|
| Unit of analysis | Unique user, counted once per period |
| Entry | First `product_view` in the period, on US Eastern dates |
| Conversion window | 7 days from entry, the same for every step |
| Step order | Each step must happen at or after the previous one |
| Step conversion | Users at a step ÷ users at the previous step |
| Total conversion | Buyers ÷ users who viewed a product |
| Checkout completion | Buyers ÷ users who started checkout |
| Payment success | Buyers ÷ users who submitted payment, grouped by the first method they tried |
| Purchase | A `payment_success` event. Later cancellations and refunds still count as completed checkouts |
| Device, platform, version | Taken from the entry event |
| Before release | August 31 to September 27, 2026 (includes Labor Day) |
| After release | September 28 to October 25, 2026 (includes Columbus Day / Indigenous Peoples' Day) |

Sessions are not the unit because a shopper often views in one session and buys in another. Counting sessions would record that person as one failure and one success.

## Data preparation

| Problem in the raw data | Rows | Treatment |
|---|---:|---|
| Repeated `event_id` from client retries | 913 | One row kept |
| No `user_id` (no tracking consent) | 2,315 | Excluded, because steps cannot be linked |
| Internal QA accounts | 314 | Excluded |
| App 6.0.0 sent `begin_checkout` instead of `checkout_start` | 414 | Mapped to one name |
| Inconsistent device labels | 1,332 | Standardized |
| Orders with two `payment_success` events | 17 orders | Shopper counted once |
| Payment errors with no code (v5 only) | 76 | Shown as `not_logged` |

The renamed event matters most. Without the mapping, the checkout step falls from 2,000 to 1,627 shoppers and the app's checkout start looks broken when only its tracking changed. `outputs/definition_sensitivity.csv` shows the effect of each rule.

## Validation

`scripts/03_validate.py` rebuilds the funnel from the raw files in pandas with a different algorithm, then compares it with the SQL result user by user. All 14 checks pass:

- Every user has the same funnel depth and device in both methods.
- Totals match the reference figures for this case (10,000 / 3,000 / 2,000 / 1,400, and both device splits).
- Every tracked purchase exists in the order system, and the reverse.
- Order value agrees at $177,785.09.

The dashboards were checked too:

- **Tableau:** opened in Tableau Public 2026.3. Page buttons and filters work, and the numbers on screen match the SQL results for all regions and for the South region after the release. The Payment page was also checked before the release.
- **Browser version:** 720 comparisons across all 50 page and filter combinations, with no differences.

Results of the 14 funnel checks are in `outputs/validation_report.csv`. The 95% confidence intervals are in `outputs/confidence_intervals.csv`.

## Run it

Python 3.13. The run takes under a minute.

```bash
pip install -r requirements.txt
python scripts/01_generate_data.py     # synthetic raw files, fixed seed
python scripts/02_run_sql.py           # runs sql/01 to sql/04, writes outputs/
python scripts/03_validate.py          # independent check
python scripts/04_build_dashboard.py   # ../web/index.html
python scripts/05_build_tableau.py     # tableau/checkout_funnel.twbx
```

## Files

| Path | Content |
|---|---|
| `SUMMARY.md` | One page: findings, recommendation, limits, next step |
| `sql/` | Staging, funnel, diagnostics and quality checks |
| `tableau/checkout_funnel.twbx` | Packaged three-page workbook with its data. Checked in Tableau Public 2026.3 |
| `../web/index.html` | Browser version of the dashboard, no server needed |
| `images/` | Screenshots of both versions |
| `docs/data_dictionary.md` | Fields, and which ones were added to the original brief |
| `docs/test_plan.md` | Tracking fixes and the A/B test proposal |
| `outputs/` | Result tables |
| `data/raw/` | Synthetic input files |

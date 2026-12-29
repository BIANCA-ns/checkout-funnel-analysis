# Where do shoppers leave the checkout?

A checkout funnel analysis for **Marlowe Vale Beauty**, a fictional US cosmetics retailer that had just released a new app checkout. Built with **SQL (DuckDB) and Tableau**, with Python for data generation and validation. All data is synthetic.

**[Open the interactive dashboard](https://bianca-ns.github.io/checkout-funnel-analysis/web/)** (runs in the browser, no Tableau needed)

[![Journey page of the checkout funnel dashboard, after the release](project/images/web-journey.png)](https://bianca-ns.github.io/checkout-funnel-analysis/web/)

**Question.** Customers complained that they could not finish paying. Which step loses shoppers, and does mobile behave differently from desktop?

**Answer.** Mobile sells less: 11.3% of mobile shoppers bought, against 18.0% on desktop. Payment is the step with the largest share of that gap (43%). The weakest point is digital wallets on the new Android version, where 34 of 111 shoppers managed to pay, against 39 of 49 on the old version.

**Recommendation.** Have the Android payments team trace the wallet timeout first, then test the fix with random assignment. The data shows where the problem sits but does not prove that the new checkout caused it.

## Where to look

| If you have | Open |
|---|---|
| 1 minute | [One-page summary](project/SUMMARY.md) |
| 5 minutes | [Full write-up: scope, metrics, validation, limits](project/README.md) |
| 10 minutes | [A/B test plan](project/docs/test_plan.md) and [data dictionary](project/docs/data_dictionary.md) |
| Tableau | [Packaged workbook](project/tableau/checkout_funnel.twbx), with its data included |
| Time for the code | [SQL queries](project/sql) and [validation script](project/scripts/03_validate.py) |

## Can the numbers be trusted?

- All 14 validation checks pass. One of them rebuilds the funnel in pandas and matches the SQL result user by user.
- Every tracked purchase exists in the order system, and the reverse. Order value agrees at $177,785.09.
- The browser dashboard matched the results in all 720 comparisons, across 50 page and filter combinations.

## Folders

- `project/` has the analysis: SQL, Tableau, Python, data, documents and images.
- `web/` has the source of the [interactive dashboard](https://bianca-ns.github.io/checkout-funnel-analysis/web/).

To rebuild everything, run the commands in [Run it](project/README.md#run-it) from inside `project/`.

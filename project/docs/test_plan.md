# Tracking fixes and test plan

## 1. Fix tracking first

| Gap | Change | Check |
|---|---|---|
| Checkout event renamed in 6.0.0 | One event schema shared by web, iOS and Android, tested before each release | No app version has zero `checkout_start` events |
| v5 often logs errors without a code | Require `error_code` on `payment_error` | Under 1% of errors have no code |
| No detail on wallet failures | Log `wallet_provider`, `response_ms`, `os_version` and `device_model` | Filled on all wallet events |
| Losses inside the wallet sheet are invisible | Add `wallet_sheet_opened` and `wallet_sheet_closed` with a reason | Opened events equal closed events |

Do not log card numbers, wallet tokens, names or addresses.

## 2. Test the fix

**Hypothesis:** correcting the wallet token request raises payment success for Android v6 shoppers who choose a wallet.

| Item | Design |
|---|---|
| Who | Android v6 shoppers, on their first wallet attempt |
| Assignment | Random by `user_id`, 50/50, fixed for the whole test |
| Control / treatment | Current token request / corrected token request |
| Primary metric | Shoppers who buy within 24 hours ÷ shoppers who tried a wallet |
| Guardrails | Duplicate charges, refund rate, checkout time, card payment success |
| Analysis | Two-sided test of two proportions at 5%, analyzed as assigned, once, at the planned size |

**Sample size** at 80% power, from the current 30.6% success rate:

| Smallest lift to detect | Shoppers per group | Weeks at current traffic |
|---:|---:|---:|
| 15 points | 164 | 11.8 |
| 20 points | 94 | 6.8 |
| 25 points | 61 | 4.4 |
| 30 points | 43 | 3.1 |

**Suggested size:** 61 per group. The gap to v5 is 49 points, so a fix that works should clear a 25-point lift easily. Traffic to v6 is still growing, so the test may finish sooner. Avoid Thanksgiving through Cyber Monday, when shopping behavior changes.

**Decision rule**

- **Interval above zero and guardrails steady:** release to everyone.
- **Interval includes zero:** keep the current version and go back to the error logs.
- **Any duplicate charges traced to the change:** stop immediately.

If the bug is confirmed as severe, ship the fix at once and hold back a small random group instead of delaying it for a test.

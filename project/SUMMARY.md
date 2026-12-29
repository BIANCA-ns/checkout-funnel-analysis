# Summary: checkout drop-off at Marlowe Vale Beauty

*For the product team. Unique shoppers, September 28 to October 25, 2026. Fictional company, synthetic data.*

**Investigate digital wallet payments on Android app version 6 first.** It is the weakest point in the checkout and has a specific error to trace.

## Findings

1. **Mobile converts less than desktop.** 11.3% of mobile viewers bought, against 18.0% on desktop. The gap is 6.7 points (95% CI 5.2 to 8.1).
2. **Payment is the step that separates them most.** 72.7% of mobile shoppers who submitted payment succeeded, against 88.9% on desktop. That step accounts for 43% of the conversion gap. View to cart accounts for 24% and cart to checkout for 21%.
3. **The drop is concentrated in Android v6.** Checkout completion there was 45.2%, against 69.5% on Android v5 in the same weeks (gap 24.4 points, 95% CI 15.8 to 32.3). On iOS, v6 was 4.9 points lower than v5, which is within the range of chance.
4. **Wallet payments are the weakest path.** On Android v6, 34 of 111 wallet shoppers bought, against 39 of 49 on v5. The first error for 49 of the 111 was `wallet_token_timeout`, a code that appears in no other version.
5. **Desktop did not move.** Its checkout completion was 79.7% before release and 80.0% after. Mobile fell from 69.7% to 61.8%.

The largest loss by headcount is earlier: 7,000 of 10,000 viewers never added to cart. Much of that is likely ordinary browsing, and the step explains less of the device gap than payment does, so it is not the first place to look.

## Recommendation

1. Have the Android payments team trace the wallet token request in v6 and reproduce the timeout.
2. Consider offering card or PayPal first on Android v6 until it is resolved.
3. Test the fix with random assignment before crediting it. See the [test plan](docs/test_plan.md).

**Size of the prize:** if Android v6 wallet shoppers succeeded at the v5 rate, there would be about 54 more buyers in four weeks (+3.9%), or roughly $3,400 at the $62.76 average order. Mobile conversion would rise from 11.3% to 12.2%. This is a scenario, not a forecast. Most of the mobile gap would remain, so it needs its own study.

## Limits

- **This is not proof of cause.** Shoppers chose when to update, so v5 and v6 users may differ in ways the data does not show.
- **Some groups are small.** The Android v5 wallet rate rests on 49 shoppers. Card payments on Android v6 also look weaker (70.0% against 82.7%), but the interval nearly reaches zero.
- **The earlier period includes Labor Day**, when shoppers may behave differently.
- **Shoppers without tracking consent are missing.** Their conversion may differ.
- **Purchases more than 7 days after the first view are not counted.** Counting them adds 50 buyers.

## Next step

Collect wallet provider response logs for the 49 timeouts, with device model, Android version and response time. If they confirm the timeout, run the A/B test.

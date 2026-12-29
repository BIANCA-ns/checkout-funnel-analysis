"""Independent check of the SQL results.

Rebuilds the funnel from the raw CSVs in pandas with a different algorithm (a step-by-step
walk through each user's ordered events, no SQL), then compares it with the SQL output and
with the case reference figures. Also computes confidence intervals and test sizes.
Exits with an error if any check fails.
"""
from math import ceil, sqrt
from pathlib import Path
from statistics import NormalDist
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
STEPS = ["product_view", "add_to_cart", "checkout_start", "shipping_submitted", "payment_submitted", "payment_success"]
FLAGS = ["viewed", "added_to_cart", "started_checkout", "submitted_shipping", "submitted_payment", "purchased"]
PERIODS = {"Before release": ("2026-08-31", "2026-09-28"), "After release": ("2026-09-28", "2026-10-26")}
z = NormalDist().inv_cdf

ev = pd.read_csv(ROOT / "data/raw/events.csv", dtype=str)
ev = ev.dropna(subset=["user_id"])
ev = ev[~ev.user_id.str.startswith("QA-")].drop_duplicates("event_id")
ev["event_name"] = ev.event_name.replace("begin_checkout", "checkout_start")
ev["device"] = ev.device.str.strip().str.lower()
ev["ts"] = pd.to_datetime(ev.event_timestamp, utc=True)
ev = ev[ev.event_name.isin(STEPS)].sort_values(["user_id", "ts", "event_id"])
by_user = {uid: list(zip(g.event_name, g.ts, g.device)) for uid, g in ev.groupby("user_id", sort=False)}

rows = []
for period, (start, end) in PERIODS.items():
    start, end = (pd.Timestamp(t, tz="America/New_York") for t in (start, end))
    for uid, history in by_user.items():
        depth, entered, device = 0, None, None
        for name, ts, dev in history:
            if depth == 0:
                if name == STEPS[0] and start <= ts < end:
                    depth, entered, device = 1, ts, dev
            elif ts - entered >= pd.Timedelta(days=7):
                break
            else:
                while depth < 6 and name == STEPS[depth]:
                    depth += 1
        if depth:
            rows.append((period, uid, device, depth))
walk = pd.DataFrame(rows, columns=["period", "user_id", "device", "depth"])
sql = pd.read_csv(ROOT / "outputs/funnel_users.csv")

checks = []


def check(name, expected, actual):
    checks.append((name, expected, actual, "PASS" if expected == actual else "FAIL"))


both = sql.merge(walk, on=["period", "user_id"], how="outer", suffixes=("", "_walk"), indicator=True)
check("Users found by only one method", 0, int((both._merge != "both").sum()))
check("Users with a different funnel depth", 0, int((both[FLAGS].sum(axis=1) != both.depth).sum()))
check("Users with a different device", 0, int((both.device != both.device_walk).sum()))

after = walk[walk.period == "After release"]
reach = lambda d, n: int((d.depth >= n).sum())
for label, step, ref in (("viewers", 1, 10000), ("carts", 2, 3000), ("checkouts", 3, 2000), ("buyers", 6, 1400)):
    check(f"Case reference: {label}", ref, reach(after, step))
for dev, viewers, buyers in (("desktop", 4000, 720), ("mobile", 6000, 680)):
    d = after[after.device == dev]
    check(f"Case reference: {dev} viewers", viewers, reach(d, 1))
    check(f"Case reference: {dev} buyers", buyers, reach(d, 6))
check("Case reference: total conversion %", 14.0, round(100 * reach(after, 6) / reach(after, 1), 1))

raw_ev = pd.read_csv(ROOT / "data/raw/events.csv", dtype=str)
raw_od = pd.read_csv(ROOT / "data/raw/orders.csv", dtype=str)
paid = set(raw_ev.loc[raw_ev.event_name == "payment_success", "order_id"])
check("Orders without a matching payment event, and the reverse", 0, len(paid ^ set(raw_od.order_id)))
bought = sql[sql.purchased == 1]
check("SQL order value equals order-system value (USD)",
      round(float(raw_od[raw_od.order_id.isin(bought.order_id)].amount.astype(float).sum()), 2),
      round(float(bought.order_amount_usd.sum()), 2))

report = pd.DataFrame(checks, columns=["check", "expected", "actual", "result"])
report.to_csv(ROOT / "outputs/validation_report.csv", index=False)
print(report.to_string(index=False))


# ---- uncertainty: Newcombe interval for a difference of two proportions ----
def wilson(x, n, q=z(.975)):
    p, d = x / n, 1 + q * q / n
    mid, half = (p + q * q / (2 * n)) / d, q * sqrt(p * (1 - p) / n + q * q / (4 * n * n)) / d
    return mid - half, mid + half


def compare(label, x1, n1, x2, n2):
    p1, p2 = x1 / n1, x2 / n2
    (l1, u1), (l2, u2) = wilson(x1, n1), wilson(x2, n2)
    low = p1 - p2 - sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    high = p1 - p2 + sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return dict(comparison=label, rate_a_pct=100 * p1, n_a=n1, rate_b_pct=100 * p2, n_b=n2,
                diff_pts=100 * (p1 - p2), ci95_low=100 * low, ci95_high=100 * high)


def seg(num, den, **where):
    d = sql
    for key, value in where.items():
        d = d[d[key] == value]
    return int(d[num].sum()), int(d[den].sum())


A, V5, V6 = dict(period="After release"), "v5 (legacy)", "v6 (redesign)"
cc, ps = ("purchased", "started_checkout"), ("purchased", "submitted_payment")
ci = pd.DataFrame([
    compare("Total conversion: desktop vs mobile, after release",
            *seg("purchased", "viewed", device="desktop", **A), *seg("purchased", "viewed", device="mobile", **A)),
    compare("Mobile checkout completion: after vs before release",
            *seg(*cc, device="mobile", **A), *seg(*cc, device="mobile", period="Before release")),
    compare("Desktop checkout completion: after vs before release",
            *seg(*cc, device="desktop", **A), *seg(*cc, device="desktop", period="Before release")),
    compare("Android checkout completion: v6 vs v5, after release",
            *seg(*cc, platform="Android", version_group=V6, **A), *seg(*cc, platform="Android", version_group=V5, **A)),
    compare("iOS checkout completion: v6 vs v5, after release",
            *seg(*cc, platform="iOS", version_group=V6, **A), *seg(*cc, platform="iOS", version_group=V5, **A)),
    compare("Android wallet payment success: v6 vs v5, after release",
            *seg(*ps, platform="Android", version_group=V6, first_payment_method="wallet", **A),
            *seg(*ps, platform="Android", version_group=V5, first_payment_method="wallet", **A)),
    compare("Android card payment success: v6 vs v5, after release",
            *seg(*ps, platform="Android", version_group=V6, first_payment_method="card", **A),
            *seg(*ps, platform="Android", version_group=V5, first_payment_method="card", **A)),
]).round(1)
ci.to_csv(ROOT / "outputs/confidence_intervals.csv", index=False)
print("\n" + ci.to_string(index=False))

# ---- users per arm for a two-sided test, alpha 5%, power 80% ----
x, n = seg(*ps, platform="Android", version_group=V6, first_payment_method="wallet", **A)
p0, sizes = x / n, []
for lift in (.15, .20, .25, .30, .40):
    p1 = p0 + lift
    pbar = (p0 + p1) / 2
    per_arm = ceil((z(.975) * sqrt(2 * pbar * (1 - pbar)) + z(.8) * sqrt(p0 * (1 - p0) + p1 * (1 - p1))) ** 2 / lift ** 2)
    sizes.append(dict(baseline_pct=round(100 * p0, 1), lift_pts=round(100 * lift), users_per_arm=per_arm,
                      weeks_at_current_traffic=round(2 * per_arm / (n / 4), 1)))
sizes = pd.DataFrame(sizes)
sizes.to_csv(ROOT / "outputs/test_sample_size.csv", index=False)
print("\n" + sizes.to_string(index=False))

if (report.result == "FAIL").any():
    raise SystemExit("Validation failed")

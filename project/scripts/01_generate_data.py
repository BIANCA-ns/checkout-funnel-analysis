"""Generate the synthetic Marlowe Vale Beauty clickstream, orders and users files.

Everything here is fictional. The seed is fixed, so the output is identical on every run.
The step counts by segment are design inputs (see CELLS); the launch-window totals
reconcile to the case reference: 10,000 -> 3,000 -> 2,000 -> 1,400.

    python scripts/01_generate_data.py
"""
from pathlib import Path
import numpy as np
import pandas as pd

SEED = 20261003
rng = np.random.default_rng(SEED)
OUT = Path(__file__).resolve().parents[1] / "data" / "raw"
OUT.mkdir(parents=True, exist_ok=True)

ET = "America/New_York"
BASE_START = pd.Timestamp("2026-08-31")   # Monday; four weeks before release (includes Labor Day)
LAUNCH_START = pd.Timestamp("2026-09-28")  # Monday; v6 staged rollout begins

# segment: viewers, carts, checkouts, shipping submitted,
#          {method: (first payment attempts, buyers)}
CELLS = {
    "baseline": {
        ("desktop", "Web", "web"): (3900, 1240, 870, 826, dict(card=(503, 446), wallet=(125, 110), paypal=(155, 137))),
        ("mobile", "iOS", "v5"): (3000, 870, 565, 520, dict(card=(236, 194), wallet=(184, 152), paypal=(63, 51))),
        ("mobile", "Android", "v5"): (2500, 720, 465, 428, dict(card=(232, 188), wallet=(108, 87), paypal=(58, 46))),
    },
    "launch": {
        ("desktop", "Web", "web"): (4000, 1280, 900, 855, dict(card=(520, 463), wallet=(130, 115), paypal=(160, 142))),
        ("mobile", "iOS", "v5"): (1250, 362, 230, 213, dict(card=(96, 80), wallet=(76, 62), paypal=(26, 21))),
        ("mobile", "Android", "v5"): (1150, 328, 210, 193, dict(card=(104, 86), wallet=(49, 39), paypal=(26, 21))),
        ("mobile", "iOS", "v6"): (1930, 552, 350, 322, dict(card=(130, 104), wallet=(132, 100), paypal=(35, 27))),
        ("mobile", "Android", "v6"): (1670, 478, 310, 284, dict(card=(120, 84), wallet=(111, 34), paypal=(30, 22))),
    },
}
WEEK_W = {"v5": [.40, .28, .19, .13], "v6": [.15, .24, .29, .32], "web": [.25, .255, .25, .245]}
HOUR_W = np.array([2, 1, 1, 1, 1, 2, 3, 4, 5, 6, 6, 6, 7, 6, 6, 6, 6, 7, 8, 10, 11, 11, 8, 5], float)
HOUR_W /= HOUR_W.sum()
REGIONS, REGION_P = ["South", "West", "Midwest", "Northeast"], [.385, .235, .21, .17]
PRODUCTS = [f"P{n:03d}" for n in range(1, 61)]

events, orders, users = [], [], {}
seq = {"user": 100000, "session": 500000, "order": 800000}


def next_id(kind, prefix):
    seq[kind] += 1
    return f"{prefix}{seq[kind]}"


def secs(low, high):
    return pd.Timedelta(seconds=int(rng.integers(low, high)))


def entry_time(start, version, period):
    weights = WEEK_W[version] if period == "launch" else [.26, .25, .245, .245]
    week = rng.choice(4, p=np.array(weights) / sum(weights))
    day = rng.choice(7, p=[.14, .135, .135, .135, .14, .155, .16])
    return start + pd.Timedelta(days=int(week * 7 + day), hours=int(rng.choice(24, p=HOUR_W))) + secs(0, 3600)


def app_version(version, ts):
    if version == "web":
        return "web-2026.8"
    if version == "v5":
        return str(rng.choice(["5.8.2", "5.9.0"], p=[.25, .75]))
    return "6.1.0" if ts >= pd.Timestamp("2026-10-13") and rng.random() < .75 else "6.0.0"


def emit(uid, sid, name, ts, ctx, product=None, order=None, method=None, error=None):
    # v6.0.0 shipped with the checkout event renamed: a real-world instrumentation break.
    if name == "checkout_start" and ctx["app_version"] == "6.0.0":
        name = "begin_checkout"
    events.append((uid, sid, name, ts, ctx["device"], ctx["platform"], ctx["app_version"],
                   product, order, method, error))


def place_order(uid, sid, ts, ctx, product, method):
    oid = next_id("order", "O")
    amount = round(float(np.clip(rng.lognormal(4.05, .45), 12, 260)), 2)
    status = str(rng.choice(["completed", "cancelled", "refunded"], p=[.945, .025, .03]))
    emit(uid, sid, "payment_success", ts, ctx, product, oid, method)
    orders.append((oid, uid, ts + secs(1, 4), status, amount))


def error_code(ctx, version, method):
    if version == "v6" and ctx["platform"] == "Android" and method == "wallet" and rng.random() < .88:
        return "wallet_token_timeout"
    if version == "v5" and rng.random() < .30:
        return None                     # legacy builds often log the error without a code
    return str(rng.choice(["card_declined", "insufficient_funds", "address_mismatch", "network_timeout"],
                          p=[.42, .22, .18, .18]))


def journey(uid, seg, start, period, depth, method=None, late_purchase=False, entry=None):
    """depth: 1 view, 2 cart, 3 checkout, 4 shipping, 5 payment submitted, 6 purchased."""
    device, platform, version = seg
    ts = entry or entry_time(start, version, period)
    ctx = dict(device=device, platform=platform, app_version=app_version(version, ts))
    period_end = start + pd.Timedelta(days=28)
    entered, sid = ts, next_id("session", "S")
    product = str(rng.choice(PRODUCTS))
    emit(uid, sid, "product_view", ts, ctx, product)
    for _ in range(rng.poisson(1.1)):
        ts += secs(20, 240)
        emit(uid, sid, "product_view", ts, ctx, str(rng.choice(PRODUCTS)))
    # some shoppers come back in a second session, occasionally on another device
    if rng.random() < .16:
        back = ts + pd.Timedelta(hours=float(rng.uniform(3, 90)))
        if back < period_end - pd.Timedelta(minutes=5):
            ts, sid, view_ctx = back, next_id("session", "S"), ctx
            if rng.random() < .15:
                view_ctx = (dict(device="mobile", platform="iOS", app_version="5.9.0") if device == "desktop"
                            else dict(device="desktop", platform="Web", app_version="web-2026.8"))
            emit(uid, sid, "product_view", ts, view_ctx, product)
            if view_ctx is not ctx:
                ts, sid = ts + secs(300, 3000), next_id("session", "S")
    if depth < 2:
        return entered
    ts += secs(15, 400)
    emit(uid, sid, "add_to_cart", ts, ctx, product)
    if depth < 3:
        return entered
    ts += secs(20, 900)
    emit(uid, sid, "checkout_start", ts, ctx, product)
    if depth < 4:
        return entered
    ts += secs(35, 260)
    emit(uid, sid, "shipping_submitted", ts, ctx, product)
    if depth < 5:
        return entered
    ts += secs(20, 200)
    emit(uid, sid, "payment_submitted", ts, ctx, product, method=method)
    bought = depth == 6
    if rng.random() < (.09 if bought else (.86 if version == "v6" and platform == "Android" and method == "wallet" else .62)):
        ts += secs(3, 35)
        emit(uid, sid, "payment_error", ts, ctx, product, method=method, error=error_code(ctx, version, method))
        if bought or rng.random() < .35:
            retry = method if rng.random() < .6 else "card"
            ts += secs(15, 150)
            emit(uid, sid, "payment_submitted", ts, ctx, product, method=retry)
            if bought:
                method = retry
            else:
                ts += secs(3, 35)
                emit(uid, sid, "payment_error", ts, ctx, product, method=retry, error=error_code(ctx, version, retry))
    if bought:
        place_order(uid, sid, ts + secs(2, 9), ctx, product, method)
    elif late_purchase:
        # comes back and pays after the 7-day conversion window has closed
        place_order(uid, next_id("session", "S"), entered + pd.Timedelta(days=float(rng.uniform(7.3, 12.5))), ctx, product, method)
    return entered


early_baseline = {}
for period, start in (("baseline", BASE_START), ("launch", LAUNCH_START)):
    for seg, (viewers, carts, checkouts, shipped, pay) in CELLS[period].items():
        attempts = sum(a for a, _ in pay.values())
        plan = [(1, None)] * (viewers - carts) + [(2, None)] * (carts - checkouts)
        plan += [(3, None)] * (checkouts - shipped) + [(4, None)] * (shipped - attempts)
        for method, (tried, bought) in pay.items():
            plan += [(6, method)] * bought + [(5, method)] * (tried - bought)
        rng.shuffle(plan)
        returning = early_baseline.get(seg[1], [])
        late_left = 14 if period == "baseline" else 10
        for i, (depth, method) in enumerate(plan):
            depth = int(depth)
            if period == "launch" and returning and rng.random() < .09:
                uid = returning.pop()
            else:
                uid = next_id("user", "U")
                users[uid] = str(rng.choice(REGIONS, p=REGION_P))
            late, entry = False, None
            if depth == 5 and late_left and rng.random() < .3:
                late, late_left = True, late_left - 1
                entry = entry_time(start, seg[2], period)
                while entry > start + pd.Timedelta(days=20):
                    entry = entry_time(start, seg[2], period)
            entered = journey(uid, seg, start, period, depth, method, late, entry)
            if period == "baseline" and entered < pd.Timestamp("2026-09-12") and not late:
                early_baseline.setdefault(seg[1], []).append(uid)

# Reorders from a saved cart: checkout activity with no product view in the window
for start in (BASE_START, LAUNCH_START):
    for _ in range(70):
        uid = next_id("user", "U")
        users[uid] = str(rng.choice(REGIONS, p=REGION_P))
        seg = [("desktop", "Web", "web"), ("mobile", "iOS", "v5"), ("mobile", "Android", "v5")][rng.integers(3)]
        ts = entry_time(start, seg[2], "baseline")
        ctx = dict(device=seg[0], platform=seg[1], app_version=app_version(seg[2], ts))
        sid, product = next_id("session", "S"), str(rng.choice(PRODUCTS))
        for name in ("add_to_cart", "checkout_start", "shipping_submitted"):
            emit(uid, sid, name, ts, ctx, product)
            ts += secs(20, 200)
        emit(uid, sid, "payment_submitted", ts, ctx, product, method="card")
        if rng.random() < .6:
            place_order(uid, sid, ts + secs(2, 9), ctx, product, "card")

# Shoppers who declined tracking consent: events arrive with no user_id
for period, start in (("baseline", BASE_START), ("launch", LAUNCH_START)):
    segs = list(CELLS[period])
    size = np.array([CELLS[period][s][0] for s in segs], float)
    for _ in range(330):
        seg = segs[rng.choice(len(segs), p=size / size.sum())]
        depth = int(rng.choice([1, 2, 3, 4, 5, 6], p=[.70, .10, .02, .01, .03, .14]))
        journey(None, seg, start, period, depth, "card" if depth >= 5 else None)

# Internal QA accounts
for n in range(1, 15):
    for _ in range(3):
        journey(f"QA-{n:02d}", ("mobile", "Android", "v6"), LAUNCH_START, "launch", 6, "card")

ev = pd.DataFrame(events, columns=["user_id", "session_id", "event_name", "event_timestamp", "device", "platform",
                                   "app_version", "product_id", "order_id", "payment_method", "error_code"])
od = pd.DataFrame(orders, columns=["order_id", "user_id", "order_date", "status", "amount"])
od.loc[od.user_id.fillna("").str.startswith("QA-"), "amount"] = 1.00
# Timestamps are designed in US Eastern and stored in UTC, as an event collector would
for frame, col in ((ev, "event_timestamp"), (od, "order_date")):
    frame[col] = (frame[col].dt.tz_localize(ET, ambiguous=True, nonexistent="shift_forward")
                  .dt.tz_convert("UTC").dt.tz_localize(None).dt.floor("s"))
ev = ev.sort_values(["event_timestamp", "session_id"], kind="stable").reset_index(drop=True)
ev.insert(0, "event_id", [f"E{n:07d}" for n in range(1, len(ev) + 1)])

# Quality defects: messy device labels, client retries (same event_id), double-fired purchases (new event_id)
messy = rng.random(len(ev)) < .02
ev.loc[messy, "device"] = ev.loc[messy, "device"].map({"mobile": "Mobile ", "desktop": "DESKTOP"})
retries = ev[rng.random(len(ev)) < .014]
double = ev[ev.event_name.eq("payment_success")].sample(18, random_state=SEED).copy()
double["event_id"] = [f"E9{n:06d}" for n in range(len(double))]
double["event_timestamp"] += pd.Timedelta(seconds=1)
ev = pd.concat([ev, retries, double]).sort_values(["event_timestamp", "event_id"], kind="stable")

fmt = "%Y-%m-%d %H:%M:%S"
ev.to_csv(OUT / "events.csv", index=False, date_format=fmt)
od.sort_values("order_id").to_csv(OUT / "orders.csv", index=False, date_format=fmt)
pd.DataFrame(sorted(users.items()), columns=["user_id", "region"]).to_csv(OUT / "users.csv", index=False)
print(f"events {len(ev):,} | orders {len(od):,} | users {len(users):,}")

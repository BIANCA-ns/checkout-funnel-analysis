"""Embed the aggregated results in scripts/dashboard_template.html and write ../web/index.html.

The page carries counts only (no user IDs) and needs no server or library.
"""
import json
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
u = pd.read_csv(ROOT / "outputs/funnel_users.csv")
flags = ["viewed", "added_to_cart", "started_checkout", "submitted_shipping", "submitted_payment", "purchased"]
dims = ["period", "region", "entry_week", "device", "platform", "version_group"]

cube = u.groupby(dims, as_index=False)[flags].sum()
pay = u[u.submitted_payment == 1].fillna({"first_error_code": ""})
pay = pay.groupby(["period", "region", "device", "platform", "version_group", "first_payment_method", "first_error_code"],
                  as_index=False).agg(tried=("viewed", "size"), bought=("purchased", "sum"))
data = {name: {"cols": list(df.columns), "rows": df.values.tolist()} for name, df in (("cube", cube), ("pay", pay))}
page = (ROOT / "scripts/dashboard_template.html").read_text(encoding="utf-8")
page = page.replace("/*DATA*/null", json.dumps(data, separators=(",", ":"), default=int))
(ROOT.parent / "web/index.html").write_text(page, encoding="utf-8")
print(f"../web/index.html written, {len(page) / 1024:.0f} KB")

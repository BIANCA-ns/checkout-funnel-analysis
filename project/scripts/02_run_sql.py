"""Run the SQL files in order and export every result table to outputs/."""
import os
from pathlib import Path
import duckdb

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
Path("outputs").mkdir(exist_ok=True)
con = duckdb.connect()
for path in sorted(Path("sql").glob("*.sql")):
    con.execute(path.read_text(encoding="utf-8"))

RESULTS = ["conversion_by_device", "gap_by_step", "completion_by_version", "payment_by_method", "payment_errors",
           "weekly_completion", "completion_by_region", "wallet_scenario", "data_quality_log",
           "definition_sensitivity", "order_reconciliation", "event_coverage"]
for name in RESULTS:
    con.execute(f"COPY (FROM {name}) TO 'outputs/{name}.csv' (HEADER)")
con.execute("COPY (FROM funnel_users ORDER BY period, user_id) TO 'outputs/funnel_users.csv' (HEADER)")
print(f"{len(RESULTS)} result tables and funnel_users.csv written to outputs/")

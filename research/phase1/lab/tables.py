# Markdown tables for the Phase 1 report, straight from the result files (no number is typed by hand).
import json, sys
from pathlib import Path
H = Path(__file__).resolve().parent
J = lambda n: json.load(open(H / n)) if (H / n).exists() else None
r2, r3, d2, d3, v2c, v3c = J("result.json"), J("result_v3.json"), J("detail.json"), J("detail_v3.json"), J("vintage.json"), J("vintage_v3.json")
rs = lambda x: ("−" if x < 0 else "") + "₹{:,}".format(abs(int(x)))
cols = [("Old panel (201 stocks)", r2["old"], d2["old"]), ("v2, identical models", r2["v2_identical_models"], d2["v2_identical_models"]),
        ("v2, retrained", r2["v2_retrained"], d2["v2_retrained"])]
if r3:
    cols += [("v3, identical models", r3["v2_identical_models"], d3["v2_identical_models"] if d3 else {}), ("v3, retrained", r3["v2_retrained"], d3["v2_retrained"] if d3 else {})]
def row(name, f):
    return "| " + name + " | " + " | ".join(f(c) for c in cols) + " |"
out = ["| Book A, 2022-01 → 2026-04 | " + " | ".join(c[0] for c in cols) + " |", "|---|" + "---:|" * len(cols)]
out += [row("Net (₹5L book)", lambda c: rs(c[1]["net_rs"])),
        row("Per month (% of ₹5L)", lambda c: "%.2f%%" % c[1]["per_month_pct"]),
        row("Max drawdown", lambda c: "%.1f%%" % c[1]["max_dd_pct"]),
        row("Worst day", lambda c: rs(c[1]["worst_day_rs"])),
        row("Worst month", lambda c: rs(c[2]["worst_month_rs"]) if c[2] else "–"),
        row("Positive months", lambda c: "%.1f%%" % c[2]["positive_months_pct"] if c[2] else "–"),
        row("Profit factor (days)", lambda c: "%.2f" % c[1]["day_profit_factor"]),
        row("Winning days", lambda c: "%.1f%%" % c[1]["winning_days_pct"]),
        row("Trade days", lambda c: str(c[1]["trade_days"])),
        row("Stocks per day (median)", lambda c: "%.0f" % c[1]["rows_per_day_median"])]
for y in ("2022", "2023", "2024", "2025", "2026"):
    out.append(row(y + (" (Jan–Apr)" if y == "2026" else ""), lambda c, y=y: rs(c[1]["by_year_rs"].get(y, c[1]["by_year_rs"].get(int(y), 0)) if isinstance(c[1]["by_year_rs"], dict) else 0)))
print("\n".join(out)); print()
# changes against the old panel
hdr = ["| Against the old panel | " + " | ".join(c[0] for c in cols[1:]) + " |", "|---|" + "---:|" * (len(cols) - 1)]
def r(name, f): return "| " + name + " | " + " | ".join(f(c) for c in cols[1:]) + " |"
hdr += [r("Change in net", lambda c: rs(c[2]["diff_vs_old"]["total_rs"]) if c[2] else "–"),
        r("Days the 09:20 short changed", lambda c: "%d of %d" % (c[1]["pick_changed_days"], c[1]["of_days"])),
        r("… to a stock not in the old panel", lambda c: str(c[1]["new_pick_is_added_stock_days"])),
        r("Net on changed days: old → new", lambda c: rs(c[1]["changed_days_old_net_rs"]) + " → " + rs(c[1]["changed_days_new_net_rs"])),
        r("Change on same-pick days", lambda c: rs(c[2]["diff_vs_old"]["same_pick_days_rs"]) if c[2] else "–"),
        r("Daily-difference t-stat", lambda c: "%.2f" % c[2]["diff_vs_old"]["daily_diff_t_stat"] if c[2] else "–"),
        r("Bootstrap 90% range of the change", lambda c: rs(c[2]["diff_vs_old"]["bootstrap_90pct_rs"][0]) + " … " + rs(c[2]["diff_vs_old"]["bootstrap_90pct_rs"][1]) if c[2] else "–"),
        r("Chance the new book is better", lambda c: "%.0f%%" % (100 * c[2]["diff_vs_old"]["bootstrap_prob_better"]) if c[2] else "–")]
print("\n".join(hdr)); print()
# contributions
for c in cols:
    cb = c[1].get("contribution")
    if not cb: continue
    print("**%s** (replica %s = engine %s)" % (c[0], rs(cb["replica_total_rs"]), rs(cb["engine_total_rs"])))
    print("| Group / leg | Legs | Net |\n|---|---:|---:|")
    for k, x in cb["by_group_and_leg"].items():
        print("| %s | %d | %s |" % (k, x["legs"], rs(x["net_rs"])))
    print()

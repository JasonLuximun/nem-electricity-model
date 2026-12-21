"""Run every scenario for a full year and write results to SQLite, Excel and charts.

Usage:  python run_model.py            (full year, all scenarios)
        python run_model.py --days 14  (quick test)
"""
import argparse
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from nem_model import config as C, profiles as P, dispatch as D

OUT = Path(__file__).parent / "outputs"


def run_scenario(scn, prof, days):
    system = D.build_system(scn)
    price, gen, flow, bat, spill, ues = [], [], [], [], [], []
    for d in range(days):
        day = prof.iloc[d * 24:(d + 1) * 24]
        ts = day.index
        o = D.solve_day(system, day)
        for r in C.REGIONS:
            price.append(pd.DataFrame({"ts": ts, "region": r, "price": o["price"][r],
                                       "op_demand": day[(r, "operational_demand")].values,
                                       "ues": o["ues"][r], "spill": o["spill"][r]}))
        for g in system.gens:
            gen.append(pd.DataFrame({"ts": ts, "gen": g.name, "region": g.region, "tech": g.tech,
                                     "mw": o["gen"][g.name], "avail": o["avail"][g.name],
                                     "ef": g.ef}))
        for l in system.lines:
            lim = np.where(o["flow"][l.name] >= 0, l.limit_fwd, l.limit_rev)
            flow.append(pd.DataFrame({"ts": ts, "line": l.name, "frm": l.frm, "to": l.to,
                                      "kind": l.kind, "mw": o["flow"][l.name], "limit_mw": lim}))
        for k, b in o["bat"].items():
            bat.append(pd.DataFrame({"ts": ts, "battery": k, "region": b["region"],
                                     "charge": b["ch"], "discharge": b["dis"], "soc": b["soc"]}))
    tabs = dict(prices=pd.concat(price), generation=pd.concat(gen),
                flows=pd.concat(flow), storage=pd.concat(bat))
    for t in tabs.values():
        t.insert(0, "scenario", scn.key)
    return tabs


def summarise(tabs, scn):
    p, g, f, b = tabs["prices"], tabs["generation"], tabs["flows"], tabs["storage"]
    row = {"scenario": scn.key, "label": scn.label}
    pw = p.assign(cost=p.price * p.op_demand.clip(lower=0))
    for r in C.REGIONS:
        pr = pw[pw.region == r]
        row[f"{r}_twa_price"] = pr.price.mean()
        row[f"{r}_vwa_price"] = pr.cost.sum() / pr.op_demand.clip(lower=0).sum()
        row[f"{r}_neg_price_hrs"] = int((pr.price < 0).sum())
    row["unserved_mwh"] = p.ues.sum()
    row["forced_spill_mwh"] = p.spill.sum()
    vre = g[g.tech.isin(["wind", "solar"])]
    row["vre_curtailment_pct"] = 100 * (vre.avail - vre.mw).sum() / vre.avail.sum()
    row["emissions_mt"] = (g.mw * g.ef).sum() / 1e6
    row["gas_twh"] = g[g.tech.isin(["ccgt", "ocgt"])].mw.sum() / 1e6
    row["coal_twh"] = g[g.tech.isin(["black_coal", "brown_coal"])].mw.sum() / 1e6
    # interconnector congestion hours and congestion rent
    pr = p.pivot(index="ts", columns="region", values="price")
    for line in f.line.unique():
        fl = f[f.line == line].set_index("ts")
        binding = (fl.mw.abs() >= fl.limit_mw - 0.5)
        row[f"{line}_binding_hrs"] = int(binding.sum())
        frm, to = fl.frm.iloc[0], fl.to.iloc[0]
        rent = (fl.mw * (pr[to] - pr[frm])).sum()
        row[f"{line}_rent_musd"] = rent / 1e6
    # battery arbitrage revenue (all batteries, $m)
    bb = b.merge(p[["ts", "region", "price"]], on=["ts", "region"])
    row["battery_revenue_musd"] = ((bb.discharge - bb.charge) * bb.price).sum() / 1e6
    bb["rev"] = (bb.discharge - bb.charge) * bb.price
    for k, grp in bb.groupby("battery"):
        mw = float(k.split("_")[1])
        row[f"rev_per_mw_{k}"] = grp.rev.sum() / mw
    return row


def charts(all_tabs, summary):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    OUT.mkdir(exist_ok=True)
    prices = pd.concat([t["prices"] for t in all_tabs.values()])
    labels = {s.key: s.label for s in C.SCENARIOS}

    # 1. annual average price by region and scenario
    fig, ax = plt.subplots(figsize=(9, 4.5))
    piv = prices.groupby(["region", "scenario"]).price.mean().unstack()[[s.key for s in C.SCENARIOS]]
    piv = piv.loc[C.REGIONS]
    piv.columns = [labels[c] for c in piv.columns]
    piv.plot.bar(ax=ax, color=["#9aa0a6", "#c58af9", "#f28b82", "#1a73e8"], width=0.8)
    ax.set_ylabel("Time-weighted average price ($/MWh)")
    ax.set_xlabel("")
    ax.set_title("Annual average regional price by scenario")
    ax.legend(fontsize=8, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    plt.xticks(rotation=0)
    fig.tight_layout(); fig.savefig(OUT / "avg_price_by_region.png", dpi=150); plt.close(fig)

    # 2. NSW average diurnal price
    fig, ax = plt.subplots(figsize=(9, 4.5))
    nsw = prices[prices.region == "NSW"].assign(hour=lambda d: pd.to_datetime(d.ts).dt.hour)
    for s, c in zip(C.SCENARIOS, ["#9aa0a6", "#c58af9", "#f28b82", "#1a73e8"]):
        h = nsw[nsw.scenario == s.key].groupby("hour").price.mean()
        ax.plot(h.index, h.values, label=s.label, color=c, lw=2)
    ax.set_xlabel("Hour of day"); ax.set_ylabel("Average NSW price ($/MWh)")
    ax.set_title("NSW average price by hour of day")
    ax.legend(fontsize=8, frameon=False); ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(OUT / "nsw_diurnal_price.png", dpi=150); plt.close(fig)

    # 3. price duration curves, base scenario
    fig, ax = plt.subplots(figsize=(9, 4.5))
    base = prices[prices.scenario == "base"]
    for r in C.REGIONS:
        v = np.sort(base[base.region == r].price.values)[::-1]
        ax.plot(np.arange(len(v)) / len(v) * 100, v, label=r, lw=1.6)
    ax.set_ylim(-50, 400); ax.set_xlabel("% of hours price is exceeded")
    ax.set_ylabel("$/MWh"); ax.set_title("Price duration curves, Base 2026")
    ax.legend(frameon=False); ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(OUT / "price_duration_base.png", dpi=150); plt.close(fig)


def main(days):
    OUT.mkdir(exist_ok=True)
    prof = P.build_profiles()
    all_tabs, rows = {}, []
    for scn in C.SCENARIOS:
        tabs = run_scenario(scn, prof, days)
        all_tabs[scn.key] = tabs
        rows.append(summarise(tabs, scn))
        print(f"done {scn.label}")
    summary = pd.DataFrame(rows)

    # SQLite: hourly results for every scenario + summary
    db = OUT / "nem_results.sqlite"
    db.unlink(missing_ok=True)
    with sqlite3.connect(db) as con:
        for name in ["prices", "generation", "flows", "storage"]:
            pd.concat([t[name] for t in all_tabs.values()]).assign(
                ts=lambda d: d.ts.astype(str)).to_sql(name, con, index=False)
        summary.to_sql("scenario_summary", con, index=False)
        prof.columns = [f"{r}_{s}" for r, s in prof.columns]
        prof.reset_index(names="ts").assign(ts=lambda d: d.ts.astype(str)).to_sql("inputs", con, index=False)
        con.execute("CREATE INDEX ix_prices ON prices(scenario, region, ts)")
        con.execute("CREATE INDEX ix_flows ON flows(scenario, line, ts)")

    # Excel workbook for client-style review, built from SQL queries
    with sqlite3.connect(db) as con, pd.ExcelWriter(OUT / "nem_scenario_summary.xlsx") as xw:
        summary.set_index("label").T.to_excel(xw, sheet_name="Scenario summary")
        pd.read_sql("""SELECT scenario, region, ROUND(AVG(price),2) AS twa_price,
                              ROUND(SUM(price*MAX(op_demand,0))/SUM(MAX(op_demand,0)),2) AS vwa_price,
                              SUM(price<0) AS negative_price_hours, ROUND(MAX(price),0) AS max_price
                       FROM prices GROUP BY scenario, region""", con).to_excel(
            xw, sheet_name="Regional prices", index=False)
        pd.read_sql("""SELECT scenario, line, kind,
                              SUM(ABS(mw) >= limit_mw - 0.5) AS binding_hours,
                              ROUND(AVG(mw),0) AS avg_flow_mw,
                              ROUND(MAX(mw),0) AS max_fwd_mw, ROUND(MIN(mw),0) AS max_rev_mw
                       FROM flows GROUP BY scenario, line""", con).to_excel(
            xw, sheet_name="Interconnectors", index=False)
        pd.read_sql("""SELECT scenario, tech, ROUND(SUM(mw)/1e6,2) AS twh,
                              ROUND(100.0*SUM(mw)/SUM(avail),1) AS utilisation_pct
                       FROM generation GROUP BY scenario, tech""", con).to_excel(
            xw, sheet_name="Generation mix", index=False)

    charts(all_tabs, summary)
    summary.to_csv(OUT / "scenario_summary.csv", index=False)
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=365)
    a = ap.parse_args()
    s = main(a.days)
    pd.set_option("display.width", 200)
    print(s.set_index("label").T.round(2).to_string())

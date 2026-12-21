"""Network-constrained least-cost dispatch, solved as a linear program.

For each day (24 hourly intervals) the model minimises total cost subject to:
  * nodal energy balance in each region (its dual is the regional price),
  * DC power flow on AC interconnectors: F = (theta_from - theta_to) / x * BASE_MVA,
  * thermal limits on every interconnector; HVDC links as controllable flows
    with linear losses (split into forward and reverse variables),
  * generator availability, minimum stable generation for coal,
  * daily hydro energy budgets,
  * battery power, energy and state-of-charge dynamics (cyclic each day).
Solved with HiGHS through scipy.optimize.linprog.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.optimize import linprog

from . import config as C

T = 24


@dataclass
class System:
    gens: list
    lines: list
    batteries: list


def build_system(scn: C.Scenario) -> System:
    gens = [g for g in C.FLEET if g.name not in scn.retire]
    lines = [l for l in C.LINES if l.name not in scn.remove_lines]
    bats = [C.Battery(b.region, b.power, b.hours, b.eta_c, b.eta_d) for b in C.BATTERIES]
    for region, (mw, hrs) in scn.add_battery.items():
        bats.append(C.Battery(region, mw, hrs))
    return System(gens, lines, bats)


class _Index:
    """Allocates contiguous blocks of variable indices."""

    def __init__(self):
        self.n = 0
        self.blocks = {}

    def add(self, key, size=T):
        self.blocks[key] = np.arange(self.n, self.n + size)
        self.n += size
        return self.blocks[key]


def solve_day(system: System, prof_day: pd.DataFrame):
    R = C.REGIONS
    ix = _Index()
    cost, lb, ub = [], [], []

    def var(key, c, lo, hi):
        idx = ix.add(key)
        cost.extend(np.broadcast_to(c, T))
        lb.extend(np.broadcast_to(lo, T))
        ub.extend(np.broadcast_to(hi, T))
        return idx

    # --- variables -------------------------------------------------------
    avail = {}
    for g in system.gens:
        if g.tech == "wind":
            a = g.cap * prof_day[(g.region, "wind_cf")].values
        elif g.tech == "solar":
            a = g.cap * prof_day[(g.region, "solar_cf")].values
        elif g.tech == "hydro":
            a = np.full(T, g.cap)
        else:
            a = np.full(T, g.cap * C.AVAIL[g.tech])
        avail[g.name] = a
        var(("gen", g.name), g.cost, a * g.min_frac, a)

    for b in system.batteries:
        k = f"{b.region}_{b.power:.0f}_{b.hours:.0f}"
        b.key = k
        var(("ch", k), 0.0, 0.0, b.power)
        var(("dis", k), 1.0, 0.0, b.power)          # $1/MWh wear cost avoids degenerate cycling
        var(("soc", k), 0.0, 0.0, b.energy)

    for r in R:
        fixed = r == C.REF_REGION
        var(("theta", r), 0.0, 0.0 if fixed else -np.inf, 0.0 if fixed else np.inf)
        var(("ues", r), C.MARKET_PRICE_CAP, 0.0, np.inf)       # unserved energy
        var(("spill", r), -C.MARKET_FLOOR, 0.0, np.inf)         # forced surplus spill

    for l in system.lines:
        if l.kind == "AC":
            var(("flow", l.name), 0.0, -l.limit_rev, l.limit_fwd)
        else:   # HVDC: separate forward / reverse flows so losses stay linear
            # $0.5/MWh wheeling charge stops the LP "burning" surplus energy by
            # running a link both ways at once during negative prices
            var(("fwd", l.name), 0.5, 0.0, l.limit_fwd)
            var(("rev", l.name), 0.5, 0.0, l.limit_rev)

    B = ix.blocks
    rows, cols, vals, beq = [], [], [], []
    eq_row = 0
    bal_rows = {}

    def put(row, idx, v):
        rows.extend(np.broadcast_to(row, len(idx)) if np.isscalar(row) else row)
        cols.extend(idx)
        vals.extend(np.broadcast_to(v, len(idx)))

    # --- nodal balance: gen + dis - ch + inflow - outflow + ues - spill = demand
    for r in R:
        rr = np.arange(eq_row, eq_row + T)
        bal_rows[r] = rr
        for g in system.gens:
            if g.region == r:
                put(rr, B[("gen", g.name)], 1.0)
        for b in system.batteries:
            if b.region == r:
                put(rr, B[("dis", b.key)], 1.0)
                put(rr, B[("ch", b.key)], -1.0)
        for l in system.lines:
            if l.kind == "AC":
                if l.to == r:
                    put(rr, B[("flow", l.name)], 1.0)
                if l.frm == r:
                    put(rr, B[("flow", l.name)], -1.0)
            else:
                if l.to == r:
                    put(rr, B[("fwd", l.name)], 1.0 - l.loss)
                    put(rr, B[("rev", l.name)], -1.0)
                if l.frm == r:
                    put(rr, B[("fwd", l.name)], -1.0)
                    put(rr, B[("rev", l.name)], 1.0 - l.loss)
        put(rr, B[("ues", r)], 1.0)
        put(rr, B[("spill", r)], -1.0)
        beq.extend(prof_day[(r, "operational_demand")].values)
        eq_row += T

    # --- DC power flow on AC lines: F - (th_from - th_to) * BASE / x = 0
    for l in system.lines:
        if l.kind != "AC":
            continue
        rr = np.arange(eq_row, eq_row + T)
        k = C.BASE_MVA / l.x_pu
        put(rr, B[("flow", l.name)], 1.0)
        put(rr, B[("theta", l.frm)], -k)
        put(rr, B[("theta", l.to)], k)
        beq.extend(np.zeros(T))
        eq_row += T

    # --- battery state of charge: soc_t - soc_{t-1} - eta_c ch_t + dis_t / eta_d = 0
    for b in system.batteries:
        soc0 = 0.5 * b.energy
        for t in range(T):
            put(eq_row, [B[("soc", b.key)][t]], 1.0)
            if t > 0:
                put(eq_row, [B[("soc", b.key)][t - 1]], -1.0)
            put(eq_row, [B[("ch", b.key)][t]], -b.eta_c)
            put(eq_row, [B[("dis", b.key)][t]], 1.0 / b.eta_d)
            beq.append(soc0 if t == 0 else 0.0)
            eq_row += 1
        # cyclic: end the day where it started
        put(eq_row, [B[("soc", b.key)][T - 1]], 1.0)
        beq.append(soc0)
        eq_row += 1

    A_eq = sp.csr_matrix((vals, (rows, cols)), shape=(eq_row, ix.n))

    # --- hydro daily energy budgets (inequalities)
    ur, uc, uv, bub = [], [], [], []
    k = 0
    for g in system.gens:
        if g.tech == "hydro":
            idx = B[("gen", g.name)]
            ur.extend([k] * T); uc.extend(idx); uv.extend([1.0] * T)
            bub.append(g.cap * g.hydro_cf * T)
            k += 1
    A_ub = sp.csr_matrix((uv, (ur, uc)), shape=(k, ix.n))

    res = linprog(np.array(cost), A_ub=A_ub, b_ub=np.array(bub), A_eq=A_eq, b_eq=np.array(beq),
                  bounds=list(zip(lb, ub)), method="highs")
    if res.status != 0:
        raise RuntimeError(f"LP failed: {res.message}")

    x = res.x
    duals = res.eqlin.marginals
    out = {"price": {r: duals[bal_rows[r]] for r in R}}
    out["gen"] = {g.name: x[B[("gen", g.name)]] for g in system.gens}
    out["avail"] = avail
    out["flow"] = {l.name: (x[B[("flow", l.name)]] if l.kind == "AC"
                            else x[B[("fwd", l.name)]] - x[B[("rev", l.name)]]) for l in system.lines}
    out["hvdc"] = {l.name: (x[B[("fwd", l.name)]], x[B[("rev", l.name)]])
                   for l in system.lines if l.kind == "DC"}
    out["theta"] = {r: x[B[("theta", r)]] for r in R}
    out["ues"] = {r: x[B[("ues", r)]] for r in R}
    out["spill"] = {r: x[B[("spill", r)]] for r in R}
    out["bat"] = {b.key: dict(region=b.region, ch=x[B[("ch", b.key)]], dis=x[B[("dis", b.key)]],
                              soc=x[B[("soc", b.key)]]) for b in system.batteries}
    out["cost"] = res.fun
    return out

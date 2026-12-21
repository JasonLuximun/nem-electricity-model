"""Physics and economics checks on the dispatch model. Run: python -m pytest -q"""
import numpy as np
import pytest

from nem_model import config as C, profiles as P, dispatch as D

PROF = P.build_profiles()
DAYS = [5, 95, 185, 275]          # one day per season


@pytest.fixture(scope="module")
def solved():
    out = []
    for scn in C.SCENARIOS:
        system = D.build_system(scn)
        for d in DAYS:
            day = PROF.iloc[d * 24:(d + 1) * 24]
            out.append((scn, system, day, D.solve_day(system, day)))
    return out


def test_kirchhoff_voltage_law_around_loop(solved):
    """Around the NSW-VIC-SA loop the sum of x*F (angle drops) must be zero."""
    for scn, system, _, o in solved:
        names = {l.name for l in system.lines}
        if "EnergyConnect" not in names:
            continue
        x = {l.name: l.x_pu for l in system.lines}
        f = o["flow"]
        # VIC->NSW (VNI), NSW->SA (-EnergyConnect), SA->VIC (-Heywood)
        drop = (x["VNI"] * f["VNI"] - x["EnergyConnect"] * f["EnergyConnect"]
                - x["Heywood"] * f["Heywood"]) / C.BASE_MVA
        assert np.allclose(drop, 0, atol=1e-6)


def test_energy_balance(solved):
    for scn, system, day, o in solved:
        for r in C.REGIONS:
            net = sum(o["gen"][g.name] for g in system.gens if g.region == r)
            for b in o["bat"].values():
                if b["region"] == r:
                    net = net + b["dis"] - b["ch"]
            for l in system.lines:
                f = o["flow"][l.name]
                if l.kind == "AC":
                    net = net + (f if l.to == r else 0) - (f if l.frm == r else 0)
                else:
                    fwd, rev = o["hvdc"][l.name]
                    assert (np.minimum(fwd, rev) < 1e-3).all(), "HVDC link ran both ways"
                    if l.to == r:
                        net = net + fwd * (1 - l.loss) - rev
                    if l.frm == r:
                        net = net - fwd + rev * (1 - l.loss)
            net = net + o["ues"][r] - o["spill"][r]
            assert np.allclose(net, day[(r, "operational_demand")].values, atol=1e-3)


def test_price_equals_marginal_cost_of_interior_unit(solved):
    """LP duality: a unit strictly between its bounds sets its region's price."""
    checked = 0
    for scn, system, _, o in solved:
        for g in system.gens:
            if g.tech == "hydro":          # hydro also carries an energy-budget shadow price
                continue
            mw, av = o["gen"][g.name], o["avail"][g.name]
            interior = (mw > av * g.min_frac + 1e-3) & (mw < av - 1e-3)
            if interior.any():
                assert np.allclose(o["price"][g.region][interior], g.cost, atol=1e-4)
                checked += interior.sum()
    assert checked > 0


def test_interconnector_limits(solved):
    for scn, system, _, o in solved:
        for l in system.lines:
            f = o["flow"][l.name]
            assert (f <= l.limit_fwd + 1e-6).all() and (f >= -l.limit_rev - 1e-6).all()


def test_storage_bounds_and_cycle(solved):
    for scn, system, _, o in solved:
        for b in system.batteries:
            soc = o["bat"][b.key]["soc"]
            assert (soc >= -1e-6).all() and (soc <= b.energy + 1e-6).all()
            assert abs(soc[-1] - 0.5 * b.energy) < 1e-4

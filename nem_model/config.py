"""Static inputs for the stylised five-region NEM model.

All capacities, limits and costs are rounded, approximate public-domain figures
chosen to be representative of the National Electricity Market around 2026.
They are NOT AEMO data and the model is not calibrated against market outcomes.
"""
from dataclasses import dataclass, field

REGIONS = ["QLD", "NSW", "VIC", "SA", "TAS"]
REF_REGION = "NSW"          # voltage-angle reference bus for the DC power flow
BASE_MVA = 100.0

# Market settings (stylised)
MARKET_PRICE_CAP = 20_000.0   # $/MWh, cost of unserved energy
MARKET_FLOOR = -1_000.0       # $/MWh, cost of forced spill (rooftop / must-run surplus)
VRE_BID = -10.0               # $/MWh, renewables bid below zero (certificate revenue)

LATITUDE = {"QLD": -27.5, "NSW": -33.0, "VIC": -37.8, "SA": -34.9, "TAS": -42.9}

# Underlying demand (before rooftop PV), average MW, and seasonal character
DEMAND = {
    "QLD": dict(avg=6_600, summer=0.12, winter=0.03),
    "NSW": dict(avg=8_700, summer=0.10, winter=0.07),
    "VIC": dict(avg=5_600, summer=0.04, winter=0.10),
    "SA":  dict(avg=1_650, summer=0.07, winter=0.07),
    "TAS": dict(avg=1_200, summer=-0.04, winter=0.12),
}

SOLAR_CF = {"QLD": 0.27, "NSW": 0.25, "VIC": 0.21, "SA": 0.24, "TAS": 0.17}
WIND_CF = {"QLD": 0.33, "NSW": 0.31, "VIC": 0.34, "SA": 0.35, "TAS": 0.42}
ROOFTOP_MW = {"QLD": 6_000, "NSW": 6_500, "VIC": 5_000, "SA": 2_200, "TAS": 300}


@dataclass
class Line:
    name: str
    frm: str
    to: str
    limit_fwd: float      # MW, frm -> to
    limit_rev: float      # MW, to -> frm
    kind: str             # "AC" (flow set by physics) or "DC" (HVDC, controllable)
    x_pu: float = 0.0     # series reactance, per unit on BASE_MVA (AC only)
    loss: float = 0.0     # fractional losses on HVDC links (receiving end gets (1-loss)*F)


LINES = [
    # AC interconnectors: flows follow voltage-angle differences (DC power flow)
    Line("QNI", "QLD", "NSW", 1_200, 750, "AC", 0.050),
    Line("VNI", "VIC", "NSW", 1_400, 1_000, "AC", 0.040),
    Line("Heywood", "VIC", "SA", 650, 650, "AC", 0.060),
    Line("EnergyConnect", "SA", "NSW", 800, 800, "AC", 0.070),
    # HVDC links: flow is a decision variable, independent of angles
    Line("Directlink", "QLD", "NSW", 180, 180, "DC", loss=0.03),
    Line("Murraylink", "VIC", "SA", 220, 220, "DC", loss=0.03),
    Line("Basslink", "TAS", "VIC", 500, 480, "DC", loss=0.03),
]


@dataclass
class Gen:
    name: str
    region: str
    tech: str
    cap: float            # MW
    cost: float           # $/MWh short-run marginal cost
    ef: float = 0.0       # tCO2-e/MWh
    min_frac: float = 0.0 # minimum stable output as share of available capacity
    hydro_cf: float = 0.0 # daily energy budget as capacity factor (hydro only)


# availability derate by technology (forced outages, maintenance, fuel limits)
AVAIL = {"black_coal": 0.80, "brown_coal": 0.82, "ccgt": 0.92, "ocgt": 0.95}

FLEET = [
    # QLD
    Gen("QLD_black_coal", "QLD", "black_coal", 8_000, 45, 0.90, 0.40),
    Gen("QLD_ccgt", "QLD", "ccgt", 1_000, 130, 0.40),
    Gen("QLD_ocgt", "QLD", "ocgt", 2_000, 260, 0.60),
    Gen("QLD_hydro", "QLD", "hydro", 600, 120, 0.0, 0.0, 0.10),
    Gen("QLD_wind", "QLD", "wind", 2_500, VRE_BID),
    Gen("QLD_solar", "QLD", "solar", 4_500, VRE_BID),
    # NSW (Eraring is kept separate so it can be retired in a scenario)
    Gen("NSW_eraring", "NSW", "black_coal", 2_880, 50, 0.90, 0.40),
    Gen("NSW_black_coal", "NSW", "black_coal", 5_360, 50, 0.90, 0.40),
    Gen("NSW_ccgt", "NSW", "ccgt", 600, 130, 0.40),
    Gen("NSW_ocgt", "NSW", "ocgt", 2_000, 260, 0.60),
    Gen("NSW_hydro", "NSW", "hydro", 3_500, 110, 0.0, 0.0, 0.15),
    Gen("NSW_wind", "NSW", "wind", 3_000, VRE_BID),
    Gen("NSW_solar", "NSW", "solar", 6_000, VRE_BID),
    # VIC
    Gen("VIC_brown_coal", "VIC", "brown_coal", 4_700, 12, 1.20, 0.40),
    Gen("VIC_ocgt", "VIC", "ocgt", 2_500, 260, 0.60),
    Gen("VIC_hydro", "VIC", "hydro", 2_000, 110, 0.0, 0.0, 0.12),
    Gen("VIC_wind", "VIC", "wind", 5_000, VRE_BID),
    Gen("VIC_solar", "VIC", "solar", 2_000, VRE_BID),
    # SA
    Gen("SA_ccgt", "SA", "ccgt", 1_300, 135, 0.40),
    Gen("SA_ocgt", "SA", "ocgt", 1_500, 270, 0.60),
    Gen("SA_wind", "SA", "wind", 2_700, VRE_BID),
    Gen("SA_solar", "SA", "solar", 800, VRE_BID),
    # TAS
    Gen("TAS_hydro", "TAS", "hydro", 2_300, 70, 0.0, 0.0, 0.45),
    Gen("TAS_wind", "TAS", "wind", 600, VRE_BID),
]


@dataclass
class Battery:
    region: str
    power: float          # MW
    hours: float          # storage duration
    eta_c: float = 0.92   # charge efficiency
    eta_d: float = 0.92   # discharge efficiency (round trip ~85%)

    @property
    def energy(self):
        return self.power * self.hours


BATTERIES = [
    Battery("QLD", 1_000, 2),
    Battery("NSW", 1_500, 2),
    Battery("VIC", 1_200, 2),
    Battery("SA", 900, 2),
]


@dataclass
class Scenario:
    key: str
    label: str
    retire: list = field(default_factory=list)          # generator names removed
    remove_lines: list = field(default_factory=list)    # line names removed
    add_battery: dict = field(default_factory=dict)     # region -> (MW, hours)


SCENARIOS = [
    Scenario("base", "Base 2026"),
    Scenario("no_pec", "Without EnergyConnect", remove_lines=["EnergyConnect"]),
    Scenario("eraring_exit", "Eraring retires", retire=["NSW_eraring"]),
    Scenario("eraring_bess", "Eraring retires + 2 GW / 4 h NSW battery",
             retire=["NSW_eraring"], add_battery={"NSW": (2_000, 4)}),
]

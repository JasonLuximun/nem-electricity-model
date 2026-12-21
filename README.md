# NEM Network-Constrained Market Model

A five-region model of Australia's National Electricity Market (QLD, NSW, VIC, SA, TAS).
It solves an hourly least-cost dispatch for a full year (8,760 intervals) under four scenarios.
Regional prices come from the duals of the nodal energy balance. Interconnector flows follow
DC power-flow physics on AC lines and are controllable on HVDC links.

## What it models

- **Network:** 4 AC interconnectors (QNI, VNI, Heywood, EnergyConnect) with reactances, so flows
  around the NSW–VIC–SA loop obey Kirchhoff's laws. 3 HVDC links (Directlink, Murraylink,
  Basslink) with 3% losses.
- **Supply:** 24 aggregated generators (black and brown coal with minimum stable generation, CCGT,
  OCGT, hydro with daily energy budgets, wind, utility solar) and 2-hour batteries in four regions.
- **Demand:** synthetic hourly underlying demand minus rooftop PV, giving operational demand.
- **Market settings:** renewables bid −$10/MWh, unserved energy costs $20,000/MWh,
  forced spill costs $1,000/MWh (market floor).

## Scenarios

| Key | Description |
|---|---|
| `base` | Base 2026 fleet and network |
| `no_pec` | Counterfactual without Project EnergyConnect (SA–NSW) |
| `eraring_exit` | Eraring (2,880 MW, NSW) retires |
| `eraring_bess` | Eraring retires and a 2,000 MW / 4 h battery is added in NSW |

## Run

```bash
pip install numpy pandas scipy matplotlib openpyxl pytest
python run_model.py            # full year, all scenarios (~40 s)
python run_model.py --days 14  # quick test
python -m pytest -q            # physics and economics checks
```

## Outputs (`outputs/`)

- `nem_results.sqlite`: hourly prices, generation, flows and storage for every scenario, plus inputs and a summary table
- `nem_scenario_summary.xlsx`: review workbook (scenario summary, regional prices, interconnectors, generation mix), built from SQL queries
- `*.png`: price by region, NSW price by hour of day, price duration curves
- `scenario_summary.csv`, `run_log.txt`

## Code layout

```
nem_model/config.py     regions, lines, fleet, batteries, scenarios
nem_model/profiles.py   synthetic demand, wind and solar traces (seeded)
nem_model/dispatch.py   daily LP: DC power flow, storage, hydro budgets; HiGHS solver
run_model.py            scenario loop, SQLite / Excel / chart outputs
tests/test_model.py     KVL around the loop, energy balance, price = marginal cost, limits, storage
```

## Limitations

The inputs are rounded, approximate public figures and synthetic traces, not AEMO data. The model
is cost-based (SRMC), so it leaves out strategic bidding and understates price volatility. There is
no unit commitment, no intra-regional network, no AC losses and no FCAS. Each day is solved on its
own with cyclic storage. See the project report for the full discussion.

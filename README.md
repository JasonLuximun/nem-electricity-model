# NEM Electricity Market Model

A five-region model of Australia's National Electricity Market (QLD, NSW, VIC, SA and TAS), written in Python. It solves a full year of hourly least-cost dispatch (8,760 intervals) as linear programs and compares four scenarios.

> **All input data is synthetic.** It is structured so it can be replaced by AEMO ISP data (the 2025 IASR workbook and ISP traces). The results show how the model behaves; they are not forecasts of the real market.

## What it models

- **Dispatch:** 365 daily linear programs per scenario, each with about 1,600 variables, built with sparse matrices and solved with HiGHS through `scipy.optimize.linprog`.
- **Prices:** regional prices come from the duals of each region's energy-balance constraint.
- **Network:** DC power flow on the AC interconnectors (QNI, VNI, Heywood, EnergyConnect) using voltage angles and reactances, with thermal limits. The HVDC links (Directlink, Murraylink, Basslink) are controllable, with linear 3% losses.
- **Storage and hydro:** battery state of charge with charge and discharge efficiency; hydro runs on daily energy budgets, with water priced at its opportunity value.
- **Renewables:** wind and solar can bid below zero, so the model shows curtailment and negative-price hours.
- **Synthetic inputs:** seeded solar traces from sun position and cloud, correlated AR(1) wind, and seasonal demand, scaled to capacity factors.

## Scenarios

1. Base 2026
2. Eraring retirement
3. Eraring retirement plus a 2 GW / 4 h battery
4. No EnergyConnect (counterfactual)

## Results on the synthetic inputs

<!-- J: the price, curtailment and battery figures match outputs/scenario_summary.csv. The loop-flow hours aren't in that file, so please check that one. -->

| Finding | Value |
| --- | --- |
| Eraring's exit, NSW average price | up $47/MWh |
| 2 GW / 4 h battery, NSW average price | recovers $5/MWh |
| 2 GW / 4 h battery, renewable curtailment | 10.5% down to 8.1% |
| 2 GW / 4 h battery, arbitrage revenue | about $175k per MW per year |
| Loop flow on the NSW–VIC–SA network | 636 hours of counter-price flow |

## Outputs

![Average price by region and scenario](outputs/avg_price_by_region.png)


- 1.4 million hourly result rows stored and indexed in SQLite, analysed with SQL.
- An Excel review workbook built from the SQL queries (pandas and openpyxl).
- Charts: price duration curves, diurnal price profiles and scenario comparisons (Matplotlib).

## Getting started

```bash
git clone https://github.com/JasonLuximun/nem-electricity-model.git
cd nem-electricity-model
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python run_model.py            # full year, all four scenarios
python run_model.py --days 14  # quick test
python -m pytest -q            # physics and economics checks
```

Outputs go to `outputs/`. The repo includes the charts, the Excel review workbook, the scenario summary and the run log from a full-year run. The SQLite results database (about 1.4 million rows) is created when you run the model and is left out of the repo because of its size.

## Code layout

```
nem_model/config.py     regions, lines, fleet, batteries, scenarios
nem_model/profiles.py   synthetic demand, wind and solar traces (seeded)
nem_model/dispatch.py   daily LP: DC power flow, storage, hydro budgets; HiGHS solver
run_model.py            scenario loop, SQLite / Excel / chart outputs
tests/test_model.py     the five checks below
```

## Testing and validation

Five pytest tests check the physics and the economics:

- Kirchhoff's voltage law around the meshed network
- Energy balance in every region and hour
- Price equals the marginal cost of part-loaded units
- Interconnector flows stay within their limits
- Battery state of charge stays within its bounds

While building it I found and fixed two modelling artefacts, lossless HVDC flows and "loss burning", and sanity-checked the results against how the real NEM behaves.

## Limitations

- Inputs are synthetic until AEMO data is loaded; fleet and network figures are unverified estimates.
- It is cost-based (short-run marginal cost), so it leaves out strategic bidding and understates price volatility.
- No unit commitment, intra-regional network, AC losses or FCAS. HVDC losses are linear.
- Each day is solved on its own, with storage returning to its starting level.

## Tech stack

Python, SciPy (HiGHS solver), NumPy, pandas, SQLite, Matplotlib, openpyxl, pytest.

## How it was built

Built with AI-assisted development using Claude.

<!-- J: choose a licence (for example MIT) and add a LICENSE file. -->

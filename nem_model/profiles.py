"""Synthetic hourly demand, wind and solar traces for one weather year.

Traces are generated from simple physical and statistical rules (sun position,
correlated autoregressive wind, seasonal and daily demand shapes) and scaled to
target capacity factors. Seeded, so every run is reproducible.
"""
import numpy as np
import pandas as pd
from scipy.stats import norm

from . import config as C

HOURS = pd.date_range("2026-01-01", periods=8760, freq="h")


def _solar_shape(lat_deg: float, rng: np.random.Generator) -> np.ndarray:
    doy = HOURS.dayofyear.values
    hour = HOURS.hour.values + 0.5
    decl = np.radians(23.44) * np.sin(2 * np.pi * (284 + doy) / 365)
    lat = np.radians(lat_deg)
    hour_angle = np.radians(15 * (hour - 12))
    cosz = np.sin(lat) * np.sin(decl) + np.cos(lat) * np.cos(decl) * np.cos(hour_angle)
    clear = np.clip(cosz, 0, None) ** 1.15
    # day-level cloud factor, mean ~0.8, persistent over a few days
    days = 365
    z = np.zeros(days)
    for d in range(1, days):
        z[d] = 0.6 * z[d - 1] + rng.normal(0, 0.8)
    cloud = 0.45 + 0.55 * norm.cdf(z)
    return clear * np.repeat(cloud, 24)


def _scale_to_cf(shape: np.ndarray, cf: float) -> np.ndarray:
    prof = shape / shape.max()
    # power transform keeps the peak at 1 while matching the target mean
    lo, hi = 0.05, 5.0
    for _ in range(60):
        k = 0.5 * (lo + hi)
        if (prof ** k).mean() > cf:
            lo = k
        else:
            hi = k
    out = prof ** (0.5 * (lo + hi))
    if out.mean() < cf:          # shape too peaky to reach cf by exponent alone
        out = np.clip(out * cf / out.mean(), 0, 1)
    return out


def solar_profiles(rng):
    return {r: _scale_to_cf(_solar_shape(C.LATITUDE[r], rng), C.SOLAR_CF[r]) for r in C.REGIONS}


def wind_profiles(rng):
    """Correlated AR(1) wind across regions; correlation falls with distance."""
    order = C.REGIONS
    # rough distance-based correlation between regional wind fleets
    lon = {"QLD": 151, "NSW": 149, "VIC": 144, "SA": 138, "TAS": 146}
    lat = C.LATITUDE
    n = len(order)
    corr = np.eye(n)
    for i in range(n):
        for j in range(n):
            if i != j:
                d = np.hypot(lon[order[i]] - lon[order[j]], lat[order[i]] - lat[order[j]])
                corr[i, j] = np.exp(-d / 9.0)
    L = np.linalg.cholesky(corr)
    z = np.zeros((8760, n))
    phi = 0.97
    for t in range(1, 8760):
        z[t] = phi * z[t - 1] + np.sqrt(1 - phi ** 2) * (L @ rng.normal(size=n))
    hour = HOURS.hour.values
    out = {}
    for k, r in enumerate(order):
        diurnal = 0.15 * np.cos(2 * np.pi * (hour - 21) / 24)   # windier evenings/nights
        shape = norm.cdf(z[:, k] + diurnal) ** 1.8
        out[r] = _scale_to_cf(shape + 1e-6, C.WIND_CF[r])
    return out


def demand_profiles(rng):
    doy = HOURS.dayofyear.values
    hour = HOURS.hour.values
    out = {}
    # two-peak daily shape (morning and evening), normalised to mean 1
    daily = (1.0 + 0.10 * np.exp(-((hour - 8) ** 2) / 6) + 0.22 * np.exp(-((hour - 18.5) ** 2) / 5)
             - 0.14 * np.exp(-((hour - 3.5) ** 2) / 8))
    daily = daily / daily.mean()
    for r in C.REGIONS:
        p = C.DEMAND[r]
        summer = p["summer"] * np.exp(-(((doy - 25 + 182) % 365 - 182) ** 2) / (2 * 30 ** 2))
        winter = p["winter"] * np.exp(-((doy - 190) ** 2) / (2 * 35 ** 2))
        weather = np.zeros(8760)
        for t in range(1, 8760):
            weather[t] = 0.98 * weather[t - 1] + rng.normal(0, 0.006)
        heat = np.where((summer > 0.5 * max(p["summer"], 1e-9)) & (hour >= 12) & (hour <= 20),
                        np.clip(weather, 0, None) * 2.5, 0)
        out[r] = p["avg"] * daily * (1 + summer + winter + weather + heat)
    return out


def build_profiles(seed: int = 2026) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    solar = solar_profiles(rng)
    wind = wind_profiles(rng)
    dem = demand_profiles(rng)
    cols = {}
    for r in C.REGIONS:
        rooftop = C.ROOFTOP_MW[r] * 0.72 * solar[r]
        cols[(r, "underlying_demand")] = dem[r]
        cols[(r, "rooftop_pv")] = rooftop
        cols[(r, "operational_demand")] = dem[r] - rooftop
        cols[(r, "solar_cf")] = solar[r]
        cols[(r, "wind_cf")] = wind[r]
    df = pd.DataFrame(cols, index=HOURS)
    df.columns = pd.MultiIndex.from_tuples(df.columns, names=["region", "series"])
    return df

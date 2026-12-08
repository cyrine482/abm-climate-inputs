"""Emberger Q from synthetic ERA5-Land data, both methods (the GADM download is not exercised)."""

import numpy as np
import pandas as pd

from climpipe.config import Config
from climpipe.process.bioclimatic import classify_zones, compute_q

from .conftest import hourly_temperature_ds


def test_compute_q_monthly_means(synthetic_project):
    cfg = Config.load(synthetic_project)
    q = compute_q(cfg)
    assert q.dims == ("latitude", "longitude")
    vals = q.values[np.isfinite(q.values)]
    assert vals.size and (vals > 0).all()
    # synthetic rain increases northwards -> Q higher in the north
    assert q.isel(latitude=0).mean() > q.isel(latitude=-1).mean()
    assert set(np.unique(classify_zones(q.values))) <= {0, 1, 2, 3, 4, 5}


def test_compute_q_hourly_is_drier(synthetic_project, tmp_path):
    cfg = Config.load(synthetic_project)
    q_monthly = compute_q(cfg)
    # 12 short hourly months for 2014 (48 h each) with a 12 °C diurnal range
    root = tmp_path / "hourly"
    for m in range(1, 13):
        f = root / "2014" / f"era5land_tunisia_2014_{m:02d}.nc"
        f.parent.mkdir(parents=True, exist_ok=True)
        ds = hourly_temperature_ds(pd.date_range(f"2014-{m:02d}-01", periods=48, freq="h"))
        ds["t2m"] = ds["t2m"] + 3 + 8 * np.cos((m - 7) / 12 * 2 * np.pi)   # same seasonal cycle as the monthly data
        ds.to_netcdf(f)
    cfg.set_dotted("era5land_hourly.out_dir", str(root))
    cfg.set_dotted("era5land_monthly.end_year", 2014)
    cfg.set_dotted("bioclimatic.method", "hourly")
    q_hourly = compute_q(cfg)
    # daily max/min widen M - m, so Q (wetness) must be lower than with monthly means
    assert float(q_hourly.median()) < float(q_monthly.median())

"""Synthetic ERA5 / ERA5-Land / raster data so the pipeline can be tested without downloads."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
OCC_CSV = REPO / "data" / "inputs" / "sidi_bouzid_occurrence_for_SDM.csv"

LATS = np.round(np.arange(37.6, 30.05, -0.1), 1)   # native ERA5-Land grid, descending
LONS = np.round(np.arange(7.4, 11.75, 0.1), 1)


def _field(seed, base, amp, shape):
    rng = np.random.default_rng(seed)
    lat = LATS[:, None]
    return (base - amp * (lat - 34) + rng.normal(0, 0.3, shape)).astype("float32")


def hourly_temperature_ds(times):
    import xarray as xr

    shape = (len(LATS), len(LONS))
    diurnal = 6 * np.sin((times.hour.values - 9) / 24 * 2 * np.pi)[:, None, None]
    data = {}
    for i, v in enumerate(("t2m", "stl2", "stl3")):
        data[v] = (("valid_time", "latitude", "longitude"),
                   (273.15 + _field(i, 15, 1.5, shape)[None] + diurnal * (1 - 0.4 * i)).astype("float32"))
    return xr.Dataset(data, coords={"valid_time": times, "latitude": LATS, "longitude": LONS})


def moisture_ds(times, prev_acc=None):
    import xarray as xr

    nt, shape = len(times), (len(LATS), len(LONS))
    # tp accumulated since 00 UTC: 0.1 mm per hour everywhere, value at 00 UTC = whole previous day
    hours_since = np.where(times.hour == 0, 24, times.hour).astype("float32")
    tp = (hours_since * 1e-4)[:, None, None] * np.ones((nt,) + shape, "float32")
    d2m = 273.15 + 5 + np.zeros((nt,) + shape, "float32")
    return xr.Dataset(
        {"d2m": (("valid_time", "latitude", "longitude"), d2m),
         "swvl1": (("valid_time", "latitude", "longitude"), np.full((nt,) + shape, 0.2, "float32")),
         "swvl2": (("valid_time", "latitude", "longitude"), np.full((nt,) + shape, 0.25, "float32")),
         "tp": (("valid_time", "latitude", "longitude"), tp)},
        coords={"valid_time": times, "latitude": LATS, "longitude": LONS})


def write_raster(path, arr, west, north, res, crs="EPSG:4326", nodata=None, dtype="float32"):
    import rasterio
    from rasterio.transform import from_origin

    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1,
                       dtype=dtype, crs=crs, transform=from_origin(west, north, res, res), nodata=nodata) as dst:
        dst.write(arr.astype(dtype), 1)


@pytest.fixture(scope="session")
def synthetic_project(tmp_path_factory):
    """A complete data_root with small synthetic inputs + a config pointing at it."""
    import xarray as xr

    root = tmp_path_factory.mktemp("project")
    data = root / "data"

    # hourly temperature: 48 h of Jan 1990
    times = pd.date_range("1990-01-01 00:00", periods=48, freq="h")
    f = data / "raw/era5land_tunisia/1990/era5land_tunisia_1990_01.nc"
    f.parent.mkdir(parents=True)
    hourly_temperature_ds(times).to_netcdf(f)

    # moisture: last 24 h of Dec 1989 (as a CDS "zip folder" of 2 files) + 48 h of Jan 1990
    t_dec = pd.date_range("1989-12-31 00:00", periods=24, freq="h")
    dec = moisture_ds(t_dec)
    folder = data / "raw/era5land_moisture/1989_12"
    folder.mkdir(parents=True)
    dec[["d2m", "swvl1", "swvl2"]].to_netcdf(folder / "data_stream-oper_stepType-instant.nc")
    dec[["tp"]].to_netcdf(folder / "data_stream-oper_stepType-accum.nc")
    moisture_ds(times).to_netcdf(data / "raw/era5land_moisture/1990_01.nc")

    # monthly means 2014-2015 (tp in m/day)
    mt = pd.date_range("2014-01-01", periods=24, freq="MS")
    season = np.cos((mt.month.values - 7) / 12 * 2 * np.pi)[:, None, None]
    shape = (len(LATS), len(LONS))
    t2m = 273.15 + _field(5, 18, 1.2, shape)[None] + 8 * season
    tp = np.clip(0.002 * (LATS[:, None] - 30) / 7 * (1 - season), 0, None) * np.ones((24,) + shape)
    mdir = data / "raw/era5land_monthly"
    mdir.mkdir(parents=True)
    xr.Dataset({"t2m": (("valid_time", "latitude", "longitude"), t2m.astype("float32")),
                "tp": (("valid_time", "latitude", "longitude"), tp.astype("float32"))},
               coords={"valid_time": mt, "latitude": LATS, "longitude": LONS}
               ).to_netcdf(mdir / "era5land_monthly_tunisia.nc")

    # static layers over Sidi Bouzid (EPSG:4326)
    w, s, e, n = 8.9, 34.2, 10.3, 35.7
    rng = np.random.default_rng(1)
    hi = (int((n - s) / 0.005), int((e - w) / 0.005))
    yy, xx = np.mgrid[0:hi[0], 0:hi[1]]
    write_raster(data / "raw/gee/ndvi_dryseason_mean.tif",
                 0.1 + 0.2 * np.sin(xx / 40) * np.cos(yy / 50) + rng.normal(0, 0.02, hi), w, n, 0.005)
    write_raster(data / "raw/gee/Tunisia_DSM.tif", 300 + yy * 0.8 + 50 * np.sin(xx / 60), w, n, 0.005)
    lc = np.choose((xx // 30 + yy // 30) % 5, [10, 20, 30, 40, 60])
    write_raster(data / "inputs/worldcover_sidi_bouzid_clip.tif", lc, w, n, 0.005, nodata=0, dtype="uint8")

    # ERA5 wind (0.25°): last day of 1990 + first day of 1991, with the string expver coord of real files
    wl, wo = np.round(np.arange(37.0, 29.99, -0.25), 2), np.round(np.arange(7.0, 12.01, 0.25), 2)
    wdir = data / "raw/era5_wind"
    wdir.mkdir(parents=True)
    for year, t0 in ((1990, "1990-12-31"), (1991, "1991-01-01")):
        wt = pd.date_range(t0, periods=24, freq="h")
        u = np.full((24, wl.size, wo.size), 3.0, "float32")
        v = np.full((24, wl.size, wo.size), -4.0, "float32")          # from the north-west-ish
        u[:, :, wo > 10] = 0.0                                          # east: pure northerly wind
        xr.Dataset({"u10": (("valid_time", "latitude", "longitude"), u),
                    "v10": (("valid_time", "latitude", "longitude"), v)},
                   coords={"valid_time": wt, "latitude": wl, "longitude": wo,
                           "expver": ("valid_time", np.array(["0001"] * 24))}
                   ).to_netcdf(wdir / f"ERA5_Tunisia_wind_{year}.nc")

    shutil.copy(OCC_CSV, data / "inputs/sidi_bouzid_occurrence_for_SDM.csv")

    cfg = yaml.safe_load((REPO / "config" / "config.example.yaml").read_text())
    cfg["project"]["data_root"] = str(data)
    cfg["project"]["threads"] = 4
    cfg["region"]["boundary"] = ""
    cfg["reproject_utm"].update(start_year=1990, end_year=1990)
    cfg["moisture_tifs"].update(start_year=1990, end_year=1990)
    cfg["wind"].update(start_year=1990, end_year=1991)
    cfg["era5land_monthly"].update(start_year=2014, end_year=2015)
    cfg["align"]["static_layers"] = cfg["align"]["static_layers"][:3]
    cfg["sdm"].update(n_background=800, loo_background_sample=50)
    cfg_path = root / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    return cfg_path

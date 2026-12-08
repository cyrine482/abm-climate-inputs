"""ERA5-Land moisture -> hourly GeoTIFFs for GAMA (region, EPSG:32632).

Origin: moisture_to_tif_32632.ipynb

Reads the raw Tunisia moisture files (YYYY_MM.nc, or folder YYYY_MM/ when CDS
returned a zip), keeps the region cells, and writes one GeoTIFF per variable per
hour on EXACTLY the same 32632 pixel grid as the reprojected t2m TIFs, so
temperature and moisture share one grid in GAMA.

| Folder                         | Variable                                         | Unit  |
|--------------------------------|--------------------------------------------------|-------|
| rh_32632/<year>/rh_*.tif       | relative humidity at 2 m (d2m + hourly t2m)      | %     |
| swvl1_32632/<year>/swvl1_*.tif | soil moisture 0-7 cm                             | m3/m3 |
| swvl2_32632/<year>/swvl2_*.tif | soil moisture 7-28 cm                            | m3/m3 |
| tp_32632/<year>/tp_*.tif       | rain in the hour ending at HH (de-accumulated)   | mm    |

File names are UTC. Nearest-neighbour: no value is interpolated.
Re-running skips months already written.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from ..utils import log, month_files, standardise
from .reproject_utm import PixelMapping, build_mapping


def sat_vp(t_c):
    """Saturation vapour pressure (hPa), Magnus formula (Alduchov & Eskridge 1996), T in °C."""
    return 6.1094 * np.exp(17.625 * t_c / (t_c + 243.04))


def relative_humidity(t_c, td_c):
    return np.clip(100.0 * sat_vp(td_c) / sat_vp(t_c), 0, 100)


def deaccumulate_tp(tp: np.ndarray, times, prev_last_time=None, prev_last_tp=None) -> np.ndarray:
    """Hourly rain (mm) from ERA5-Land tp, accumulated since 00 UTC (00 UTC holds the previous day).

    tp: (time, ...) in metres. At 01 UTC the accumulation restarts, so the value is used as is.
    Any other hour = tp(t) - tp(t-1). Gaps in the time axis give NaN.
    """
    import pandas as pd

    times = pd.DatetimeIndex(times)
    prev = np.empty_like(tp, dtype="float64")
    prev[1:] = tp[:-1]
    ok_first = prev_last_time is not None and times[0] - pd.Timestamp(prev_last_time) == pd.Timedelta("1h")
    prev[0] = prev_last_tp if ok_first else np.nan
    gaps = np.r_[False, np.diff(times.values) != np.timedelta64(1, "h")]
    prev[gaps] = np.nan
    hour1 = (times.hour == 1).reshape((-1,) + (1,) * (tp.ndim - 1))
    rain = np.where(hour1, tp, tp - prev)
    return np.clip(rain, 0, None) * 1000.0  # m -> mm


class MoistureConverter:
    def __init__(self, cfg):
        s = cfg.section("moisture_tifs")
        reg = cfg.section("region")
        self.raw_dir = cfg.path(s["raw_dir"])
        self.t2m_nc_dir = cfg.path(s["t2m_nc_dir"])
        self.out_dir = cfg.path(s["out_dir"])
        self.variables = list(s["variables"])
        self.nodata = float(reg["nodata"])
        self.threads = cfg.threads
        template_dir = cfg.path(s["t2m_template_dir"])
        templates = sorted(template_dir.glob("*/t2m_*.tif"))
        if not templates:
            raise SystemExit(f"No t2m template GeoTIFF (EPSG:4326) found in {template_dir}. "
                             "Run 'extract-region' first.")
        self.mapping: PixelMapping = build_mapping(templates[0], reg["target_crs"], float(reg["res_m"]), self.nodata)
        log.info(f"{len(self.mapping.cell_lats)} x {len(self.mapping.cell_lons)} ERA5-Land cells -> "
                 f"{self.mapping.profile['width']} x {self.mapping.profile['height']} pixels of {reg['res_m']} m")

    def to_cells(self, ds):
        """Keep the region cells, in the same row/col order as the t2m TIFs."""
        return ds.sel(latitude=self.mapping.cell_lats, longitude=self.mapping.cell_lons,
                      method="nearest", tolerance=0.01)

    def open_raw_month(self, y, m):
        import xarray as xr

        files = month_files(self.raw_dir / f"{y}_{m:02d}")
        if not files:
            return None
        parts = []
        for f in files:
            with xr.open_dataset(f) as d:
                parts.append(self.to_cells(standardise(d)).load())
        return xr.merge(parts, compat="override", join="outer").transpose("time", "latitude", "longitude")

    def open_t2m_month(self, y, m):
        import xarray as xr

        f = self.t2m_nc_dir / str(y) / f"era5land_sidibouzid_{y}_{m:02d}.nc"
        if not f.exists():
            return None
        with xr.open_dataset(f) as d:
            return self.to_cells(standardise(d))["t2m"].load().transpose("time", "latitude", "longitude")

    def month_done(self, y, m, n_hours):
        for v in self.variables:
            folder = self.out_dir / f"{v}_32632" / str(y)
            if not folder.exists() or len(list(folder.glob(f"{v}_{y}{m:02d}*.tif"))) < n_hours:
                return False
        return True

    def write(self, path: Path, cells: np.ndarray):
        import rasterio

        with rasterio.open(path, "w", **self.mapping.profile) as dst:
            dst.write(self.mapping.apply(cells, self.nodata), 1)

    def process_month(self, y, m) -> str:
        import pandas as pd

        ds = self.open_raw_month(y, m)
        if ds is None:
            return f"{y}-{m:02d}: no raw file, skipped"
        times = pd.DatetimeIndex(ds.time.values)
        if self.month_done(y, m, len(times)):
            return f"{y}-{m:02d}: already done"

        data = {}
        if "rh" in self.variables:
            t2m = self.open_t2m_month(y, m)
            if t2m is None:
                return f"{y}-{m:02d}: no t2m file for RH, skipped"
            t_c = t2m.reindex(time=ds.time, method="nearest", tolerance=pd.Timedelta("5min")).values
            data["rh"] = relative_humidity(t_c, ds.d2m.values - 273.15)
        for v in ("swvl1", "swvl2"):
            if v in self.variables:
                data[v] = ds[v].values
        if "tp" in self.variables:
            py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
            prev = self.open_raw_month(py, pm)
            last_t, last_tp = (prev.time.values[-1], prev.tp.values[-1]) if prev is not None else (None, None)
            data["tp"] = deaccumulate_tp(ds.tp.values, ds.time.values, last_t, last_tp)

        jobs = []
        for v, arr in data.items():
            folder = self.out_dir / f"{v}_32632" / str(y)
            folder.mkdir(parents=True, exist_ok=True)
            for i, t in enumerate(times):
                jobs.append((folder / f"{v}_{t:%Y%m%d_%H}.tif", arr[i]))
        with ThreadPoolExecutor(max_workers=self.threads) as pool:
            list(pool.map(lambda j: self.write(*j), jobs))
        return f"{y}-{m:02d}: {len(times)} hours x {len(data)} variables"


def run(cfg) -> None:
    s = cfg.section("moisture_tifs")
    conv = MoistureConverter(cfg)
    for y in range(int(s["start_year"]), int(s["end_year"]) + 1):
        for m in range(1, 13):
            try:
                log.info(conv.process_month(y, m))
            except Exception as err:
                log.info(f"{y}-{m:02d}: FAILED ({err})")

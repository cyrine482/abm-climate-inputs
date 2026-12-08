"""ERA5 10 m wind: checks, speed & direction, hourly GeoTIFFs (EPSG:4326 + 32632), CSV for GAMA.

Origins:
  wind_analysis.ipynb, verify_clipped_wind_data.ipynb  -> check()        step wind-check
  retransform.ipynb                                    -> speed_dir()    step wind-speed-dir
  Cpmuting_speed_and_direction.ipynb,
  verifying_the_projection.ipynb                       -> tifs()         step wind-tifs
  transform_wind_nc_csv.ipynb                          -> to_csv()       step wind-csv

Input: the yearly files of `download-era5-wind`  (<wind.in_dir>/ERA5_Tunisia_wind_<year>.nc, u10/v10, 0.25°).

Wind direction is METEOROLOGICAL: the direction the wind blows FROM
(0° = from the north, 90° = from the east): dir = (270 - atan2(v, u) in degrees) mod 360.

Changes vs. the notebooks:
  * GeoTIFF names carry the UTC date and hour (wind_speed_YYYYMMDD_HH.tif in <year>/
    folders, like t2m / rh / tp) instead of hour_0001... (which loses the date).
    name_style: index keeps the old names if your GAMA model already reads them.
  * The UTM GeoTIFFs can be written on EXACTLY the t2m_32632 grid (utm_grid: t2m), so
    wind, temperature and moisture share one grid in GAMA. Nearest neighbour only:
    averaging directions in degrees would be wrong (mean of 350° and 10° is not 180°).
  * The merge of all years (wind_analysis) only reads the ERA5_Tunisia_wind_*.nc files,
    so it no longer picks up its own output (era5_wind_allyears.nc) on a re-run.
  * The daily CSV also has speed_mean = mean of the hourly speeds. `speed` (kept) is
    the speed of the daily mean vector, which is lower whenever the direction changes
    during the day.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from ..utils import log, standardise

YEAR_RE = re.compile(r"(\d{4})(?=\.nc$)")


# ---------------------------------------------------------------- helpers
def wind_speed(u, v):
    return np.hypot(u, v)


def wind_direction(u, v):
    """Meteorological direction (degrees, where the wind blows FROM)."""
    return (270.0 - np.rad2deg(np.arctan2(v, u))) % 360.0


def yearly_files(folder: Path, pattern: str, start: int, end: int) -> list[tuple[int, Path]]:
    out = []
    for f in sorted(folder.glob(pattern)):
        m = YEAR_RE.search(f.name)
        if m and start <= int(m.group(1)) <= end:
            out.append((int(m.group(1)), f))
    return out


def _section(cfg):
    return cfg.section("wind")


# ------------------------------------------------------------------ check
def inspect_file(path: Path) -> dict:
    """Variables, grid, time coverage and missing values of one NetCDF file."""
    import xarray as xr

    with xr.open_dataset(path) as raw:
        ds = standardise(raw, sort_latlon=False)
        info = {"file": path.name, "variables": " ".join(ds.data_vars)}
        if "latitude" in ds.dims:
            lat, lon = ds.latitude.values, ds.longitude.values
            info.update(lat_min=float(lat.min()), lat_max=float(lat.max()),
                        lon_min=float(lon.min()), lon_max=float(lon.max()),
                        res=float(abs(np.diff(lon[:2])[0])) if lon.size > 1 else np.nan,
                        n_lat=lat.size, n_lon=lon.size)
        if "time" in ds.dims:
            t = ds.time.values
            steps = np.unique(np.diff(t)) if t.size > 1 else []
            info.update(start=str(t.min())[:16], end=str(t.max())[:16], n_time=t.size,
                        hourly=bool(len(steps) == 1 and steps[0] == np.timedelta64(1, "h")))
        for v in ("u10", "v10"):
            if v in ds:
                a = ds[v]
                info[f"{v}_min"] = round(float(a.min()), 2)
                info[f"{v}_max"] = round(float(a.max()), 2)
                info[f"{v}_missing"] = int(a.isnull().sum())
        info["_lat"], info["_lon"] = (ds.latitude.values, ds.longitude.values) if "latitude" in ds.dims else (None, None)
    return info


def check(cfg) -> None:
    import pandas as pd

    s = _section(cfg)
    in_dir = cfg.path(s["in_dir"])
    files = yearly_files(in_dir, s.get("pattern", "ERA5_Tunisia_wind_*.nc"), int(s["start_year"]), int(s["end_year"]))
    if not files:
        raise SystemExit(f"No wind files matching {s.get('pattern')} in {in_dir}")
    rows = []
    for _, f in files:
        try:
            rows.append(inspect_file(f))
            r = rows[-1]
            log.info(f"{f.name}: {r.get('n_time')} steps {r.get('start')} -> {r.get('end')}, "
                     f"grid {r.get('n_lat')}x{r.get('n_lon')} @ {r.get('res')}°, "
                     f"missing u10/v10 {r.get('u10_missing')}/{r.get('v10_missing')}")
        except Exception as e:
            log.info(f"{f.name}: FAILED TO OPEN ({e})")

    ref = rows[0]
    same_grid = all(np.array_equal(r["_lat"], ref["_lat"]) and np.array_equal(r["_lon"], ref["_lon"]) for r in rows)
    same_vars = all(r["variables"] == ref["variables"] for r in rows)
    not_hourly = [r["file"] for r in rows if not r.get("hourly", False)]
    missing = [r["file"] for r in rows if r.get("u10_missing", 0) or r.get("v10_missing", 0)]
    years = sorted(y for y, _ in files)
    gaps = sorted(set(range(years[0], years[-1] + 1)) - set(years))

    report = pd.DataFrame([{k: v for k, v in r.items() if not k.startswith("_")} for r in rows])
    out = cfg.path(s["out_dir"]) / "wind_file_report.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    report.to_csv(out, index=False)

    log.info("=" * 60)
    log.info(f"{'✅' if same_grid else '⚠️'} same grid in all files: {same_grid}")
    log.info(f"{'✅' if same_vars else '⚠️'} same variables in all files: {same_vars}")
    log.info(f"{'✅' if not not_hourly else '⚠️'} strictly hourly: {'yes' if not not_hourly else not_hourly}")
    log.info(f"{'✅' if not missing else '⚠️'} no missing u10/v10: {'yes' if not missing else missing}")
    log.info(f"{'✅' if not gaps else '⚠️'} years {years[0]}-{years[-1]} complete: {'yes' if not gaps else gaps}")
    log.info(f"Report: {out}")

    if s.get("merge_all_years", False):
        import xarray as xr

        merged = cfg.path(s["out_dir"]) / "era5_wind_allyears.nc"
        ds = xr.open_mfdataset([str(f) for _, f in files], combine="by_coords", preprocess=standardise)
        ds.to_netcdf(merged)
        log.info(f"Merged {len(files)} years -> {merged}")


# -------------------------------------------------------------- speed/dir
def speed_dir(cfg) -> None:
    import xarray as xr

    s = _section(cfg)
    in_dir, out_dir = cfg.path(s["in_dir"]), cfg.path(s["out_dir"]) / "speed_dir_nc"
    out_dir.mkdir(parents=True, exist_ok=True)
    files = yearly_files(in_dir, s.get("pattern", "ERA5_Tunisia_wind_*.nc"), int(s["start_year"]), int(s["end_year"]))
    if not files:
        raise SystemExit(f"No wind files in {in_dir}")
    for i, (year, f) in enumerate(files, 1):
        out = out_dir / f"speed_dir_{f.name}"
        if out.exists():
            log.info(f"[{i}/{len(files)}] {f.name}: already done")
            continue
        with xr.open_dataset(f) as raw:
            ds = standardise(raw)[["u10", "v10"]].load()
        ds["wind_speed"] = wind_speed(ds.u10, ds.v10).astype("float32")
        ds["wind_speed"].attrs.update(long_name="10m wind speed", units="m s**-1")
        ds["wind_dir"] = wind_direction(ds.u10, ds.v10).astype("float32")
        ds["wind_dir"].attrs.update(long_name="10m meteorological wind direction (from which the wind blows)",
                                    units="degrees")
        tmp = out.with_suffix(".part")
        ds.to_netcdf(tmp)
        tmp.replace(out)
        log.info(f"[{i}/{len(files)}] {f.name} -> {out.name}")


# ------------------------------------------------------------------- tifs
def _utm_mapping(cfg, template_4326: Path):
    """Pixel mapping wind 0.25° grid -> UTM grid (own envelope, or the t2m_32632 grid)."""
    import rasterio

    from .reproject_utm import PixelMapping, build_mapping

    s, reg = _section(cfg), cfg.section("region")
    nodata = float(reg["nodata"])
    if s.get("utm_grid", "t2m") == "own":
        return build_mapping(template_4326, reg["target_crs"], float(s.get("utm_res_m", 5000)), nodata)

    t2m_dir = cfg.path(cfg.section("reproject_utm")["tif_dir"]) / "t2m_32632"
    ref = next(iter(sorted(t2m_dir.glob("*/t2m_*.tif"))), None)
    if ref is None:
        raise SystemExit(f"wind.utm_grid is 't2m' but no t2m_32632 GeoTIFF was found in {t2m_dir}. "
                         "Run reproject-utm first, or set wind.utm_grid: own")
    from pyproj import Transformer

    with rasterio.open(ref) as r:
        profile = r.profile.copy()
        t, w, h = r.transform, r.width, r.height
    with rasterio.open(template_4326) as src:
        src_t, src_h, src_w = src.transform, src.height, src.width
    cx = t.c + (np.arange(w) + 0.5) * t.a
    cy = t.f + (np.arange(h) + 0.5) * t.e
    gx, gy = np.meshgrid(cx, cy)
    lon, lat = Transformer.from_crs(profile["crs"], "EPSG:4326", always_xy=True).transform(gx, gy)
    col = np.floor((lon - src_t.c) / src_t.a).astype(int)
    row = np.floor((lat - src_t.f) / src_t.e).astype(int)
    inside = (row >= 0) & (row < src_h) & (col >= 0) & (col < src_w)
    profile.update(dtype="float32", nodata=nodata, compress="lzw", count=1)
    return PixelMapping(np.where(inside, row, 0), np.where(inside, col, 0), inside, profile,
                        src_t.f + src_t.e * (np.arange(src_h) + 0.5), src_t.c + src_t.a * (np.arange(src_w) + 0.5))


def tifs(cfg) -> None:
    import pandas as pd
    import rasterio
    import xarray as xr
    from concurrent.futures import ThreadPoolExecutor

    from ..utils import write_tif
    from .extract_region import subset

    s, reg = _section(cfg), cfg.section("region")
    nodata = float(reg["nodata"])
    nc_dir = cfg.path(s["out_dir"]) / "speed_dir_nc"
    tif_root = cfg.path(s["out_dir"]) / "tif"
    variables = list(s.get("tif_variables", ["wind_speed", "wind_dir"]))
    index_names = s.get("name_style", "timestamp") == "index"
    files = yearly_files(nc_dir, "speed_dir_*.nc", int(s["start_year"]), int(s["end_year"]))
    if not files:
        raise SystemExit(f"No speed/direction NetCDF in {nc_dir}. Run wind-speed-dir first.")

    mapping = None
    for year, f in files:
        with xr.open_dataset(f) as raw:
            ds = standardise(raw)
            if s.get("clip_to_region", False):
                from ..utils import region_geometry

                ds = subset(ds, region_geometry(cfg)[0], buffer_cells=0)
            ds = ds[variables].load()
        lats, lons = ds.latitude.values, ds.longitude.values
        res = float(abs(lons[1] - lons[0]))
        from rasterio.transform import from_origin

        transform = from_origin(float(lons[0]) - res / 2, float(lats[0]) + res / 2, res, res)
        times = pd.DatetimeIndex(ds.time.values)

        def name(var, i, t):
            if index_names:
                short = "speed" if var == "wind_speed" else "dir"
                return f"{f.stem}_{short}_hour_{i + 1:04d}.tif"
            return f"{var}_{t:%Y%m%d_%H}.tif"

        done = all(len(list((tif_root / f"{v}_32632" / str(year)).glob("*.tif"))) >= len(times) for v in variables)
        if done:
            log.info(f"{year}: already done")
            continue

        jobs = []
        for v in variables:
            arr = ds[v].values
            for i, t in enumerate(times):
                jobs.append((v, i, t, arr[i]))

        # 1) EPSG:4326 (native 0.25° grid)
        def write_4326(job):
            v, i, t, a = job
            write_tif(tif_root / v / str(year) / name(v, i, t), a, transform, "EPSG:4326", nodata)

        with ThreadPoolExecutor(max_workers=cfg.threads) as pool:
            list(pool.map(write_4326, jobs))

        # 2) EPSG:32632 (nearest neighbour)
        if mapping is None:
            template = tif_root / variables[0] / str(year) / name(variables[0], 0, times[0])
            mapping = _utm_mapping(cfg, template)
            log.info(f"UTM grid: {mapping.profile['width']} x {mapping.profile['height']} pixels "
                     f"({'same as t2m_32632' if s.get('utm_grid', 't2m') == 't2m' else 'own envelope'})")

        def write_utm(job):
            v, i, t, a = job
            out = tif_root / f"{v}_32632" / str(year) / name(v, i, t)
            out.parent.mkdir(parents=True, exist_ok=True)
            with rasterio.open(out, "w", **mapping.profile) as dst:
                dst.write(mapping.apply(a.astype("float32"), nodata), 1)

        with ThreadPoolExecutor(max_workers=cfg.threads) as pool:
            list(pool.map(write_utm, jobs))
        log.info(f"{year}: {len(times)} hours x {len(variables)} variables (EPSG:4326 + EPSG:32632)")


# -------------------------------------------------------------------- csv
def to_csv(cfg) -> None:
    import pandas as pd
    import xarray as xr

    s = _section(cfg)
    c = s["csv"]
    in_dir = cfg.path(s["in_dir"])
    out_dir = cfg.path(s["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    files = yearly_files(in_dir, s.get("pattern", "ERA5_Tunisia_wind_*.nc"), int(s["start_year"]), int(s["end_year"]))
    if not files:
        raise SystemExit(f"No wind files in {in_dir}")

    frames = []
    for year, f in files:
        with xr.open_dataset(f) as raw:
            ds = standardise(raw)[["u10", "v10"]]
            if c.get("mode", "mean") == "point":
                lat, lon = c["point"]
                ds = ds.sel(latitude=lat, longitude=lon, method="nearest")
            else:
                lat_min, lat_max, lon_min, lon_max = c["bbox"]
                ds = ds.sel(latitude=slice(lat_max, lat_min), longitude=slice(lon_min, lon_max))
                if ds.latitude.size == 0 or ds.longitude.size == 0:
                    raise SystemExit("wind.csv.bbox contains no ERA5 cell (cells are 0.25°): enlarge it or use mode: point")
                ds = ds.mean(dim=["latitude", "longitude"])  # component-wise vector mean
            df = ds.load().to_dataframe()[["u10", "v10"]]
        frames.append(df)
        log.info(f"{year}: {len(df)} hourly steps")

    wind = pd.concat(frames).sort_index()
    wind.index.name = "time"
    if wind.index.duplicated().any():
        raise SystemExit("Duplicate timestamps found")
    steps = wind.index.to_series().diff().dropna().unique()
    if not (len(steps) == 1 and steps[0] == pd.Timedelta("1h")):
        raise SystemExit(f"Time series is not strictly hourly: {steps}")
    if wind.isna().any().any():
        raise SystemExit("Missing values found")

    tag = c.get("name", "era5_wind")
    hourly = out_dir / f"{tag}_hourly.csv"
    # GAMA reads: column 0 = time (text, UTC), column 1 = u10, column 2 = v10 (m/s)
    wind.round(3).to_csv(hourly, date_format="%Y-%m-%d %H:%M:%S")
    log.info(f"Hourly: {len(wind)} rows -> {hourly}")

    speed_h = wind_speed(wind["u10"], wind["v10"])
    daily = wind.resample("D").mean()
    daily["speed"] = wind_speed(daily["u10"], daily["v10"])          # speed of the mean vector
    daily["speed_mean"] = speed_h.resample("D").mean()                # mean of hourly speeds
    daily["dir"] = wind_direction(daily["u10"], daily["v10"])         # direction of the mean vector
    out_daily = out_dir / f"{tag}_daily.csv"
    daily.round(3).to_csv(out_daily, date_format="%Y-%m-%d")
    log.info(f"Daily:  {len(daily)} rows -> {out_daily}")

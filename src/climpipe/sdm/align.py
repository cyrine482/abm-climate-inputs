"""Align climate summaries, NDVI, elevation, land cover and soil onto ONE common grid.

Origin: aligned_climate_layers.ipynb

1. Collapse the monthly temperature / precipitation GeoTIFFs into a few
   bioclim-style variables (with ~21 occurrence points, dozens of correlated
   monthly rasters would badly overfit MaxEnt; this mirrors WorldClim BIO vars):
       temp_mean_annual_C, temp_seasonality_std100 (BIO4 convention),
       temp_max_warmest_month_C, temp_min_coldest_month_C,
       precip_mean_annual_mm, precip_seasonality_cv
2. Reproject + resample every layer onto the region grid (target_crs, res_m).

FIXES vs. the notebook:
  * Each layer used to get its OWN grid (calculate_default_transform from its own
    bounds), so the outputs had different extents and sizes. All layers are now
    written on exactly one reference grid = region bbox (or boundary) in UTM,
    snapped to res_m. Required for elapid to stack them safely.
  * Pixels outside the source data are written as nodata (they were 0 before,
    which MaxEnt would read as real values).
  * Downsampling fine layers (NDVI 10 m, DSM 30 m, soil 250 m) to 1 km now uses
    "average" by default: bilinear only looks at 4 source pixels, so it
    effectively sub-samples instead of averaging the 1 km cell.
  * Soil layers are included (SDM.ipynb expected *_aligned soil files that the
    alignment script never produced).
  * Years are read from YYYY_MM in file names with a regex; incomplete years
    are excluded from the annual precipitation total instead of breaking the
    reshape.
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import numpy as np

from ..utils import log, region_geometry

DATE_RE = re.compile(r"(\d{4})_(\d{2})")


def reference_grid(cfg):
    """(transform, width, height, crs) of the region grid in the target CRS."""
    from pyproj import Transformer
    from rasterio.transform import from_origin

    reg = cfg.section("region")
    crs, res = reg["target_crs"], float(reg["res_m"])
    (w, s, e, n), _ = region_geometry(cfg)
    tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    lons = np.r_[np.linspace(w, e, 50), np.full(50, e), np.linspace(e, w, 50), np.full(50, w)]
    lats = np.r_[np.full(50, n), np.linspace(n, s, 50), np.full(50, s), np.linspace(s, n, 50)]
    xs, ys = tr.transform(lons, lats)
    x0, x1 = np.floor(min(xs) / res) * res, np.ceil(max(xs) / res) * res
    y0, y1 = np.floor(min(ys) / res) * res, np.ceil(max(ys) / res) * res
    return from_origin(x0, y1, res, res), int(round((x1 - x0) / res)), int(round((y1 - y0) / res)), crs


def load_monthly_stack(pattern_path: Path):
    """Monthly GeoTIFFs -> (stack[n,H,W] with NaN for nodata, profile, list of (year, month))."""
    import rasterio

    paths = sorted(pattern_path.parent.glob(pattern_path.name))
    if not paths:
        raise FileNotFoundError(f"No files matched: {pattern_path}")
    dates, arrays, profile = [], [], None
    for p in paths:
        m = DATE_RE.search(p.stem)
        if not m:
            log.info(f"  skipping {p.name}: no YYYY_MM in name")
            continue
        with rasterio.open(p) as src:
            a = src.read(1).astype("float32")
            if src.nodata is not None:
                a[a == src.nodata] = np.nan
            profile = profile or src.profile.copy()
        arrays.append(a)
        dates.append((int(m.group(1)), int(m.group(2))))
    return np.stack(arrays), profile, dates


def summarize_temperature(stack):
    with np.errstate(all="ignore"):
        return {
            "temp_mean_annual_C": np.nanmean(stack, axis=0),
            "temp_seasonality_std100": np.nanstd(stack, axis=0) * 100,  # WorldClim BIO4 convention
            "temp_max_warmest_month_C": np.nanmax(stack, axis=0),
            "temp_min_coldest_month_C": np.nanmin(stack, axis=0),
        }


def summarize_precipitation(stack, dates):
    by_year = defaultdict(list)
    for i, (y, _) in enumerate(dates):
        by_year[y].append(i)
    full = {y: idx for y, idx in by_year.items() if len(idx) == 12}
    dropped = sorted(set(by_year) - set(full))
    if dropped:
        log.info(f"  incomplete years left out of the annual total: {dropped}")
    if not full:
        raise ValueError("No complete year (12 months) of precipitation")
    annual = np.stack([stack[idx].sum(axis=0) for idx in full.values()])
    with np.errstate(all="ignore"):
        return {
            "precip_mean_annual_mm": annual.mean(axis=0),
            "precip_seasonality_cv": np.nanstd(stack, axis=0) / (np.nanmean(stack, axis=0) + 1e-6) * 100,
        }


def reproject_to_grid(src_array, src_transform, src_crs, src_nodata, grid, resampling, nodata):
    from rasterio.warp import reproject

    transform, width, height, crs = grid
    dst = np.full((height, width), nodata, dtype="float32")
    reproject(source=src_array, destination=dst, src_transform=src_transform, src_crs=src_crs,
              src_nodata=src_nodata, dst_transform=transform, dst_crs=crs, dst_nodata=nodata,
              resampling=resampling)
    return dst


def write_layer(path: Path, array, grid, nodata):
    from ..utils import write_tif

    transform, _, _, crs = grid
    write_tif(path, array.astype("float32"), transform, crs, nodata)


def align_file(src_path: Path, dst_path: Path, grid, resampling, nodata):
    import rasterio

    with rasterio.open(src_path) as src:
        arr = src.read(1).astype("float32")
        src_nodata = src.nodata
        if src_nodata is not None:
            arr[arr == src_nodata] = np.nan
        out = reproject_to_grid(arr, src.transform, src.crs, np.nan, grid, resampling, nodata)
    out[np.isnan(out)] = nodata
    write_layer(dst_path, out, grid, nodata)


def run(cfg) -> None:
    import rasterio
    from rasterio.enums import Resampling

    s = cfg.section("align")
    nodata = float(cfg["region"]["nodata"])
    out_dir = cfg.path(s["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    grid = reference_grid(cfg)
    log.info(f"Reference grid: {grid[1]} x {grid[2]} pixels, {cfg['region']['res_m']} m, {grid[3]}")

    # 1. climate summaries -> bilinear (coarse 0.1° -> 1 km)
    for label, key, fn in (("temperature", "temp_pattern", "temp"), ("precipitation", "precip_pattern", "precip")):
        pattern = s.get(key)
        if not pattern:
            continue
        try:
            stack, profile, dates = load_monthly_stack(cfg.path(pattern))
        except FileNotFoundError as e:
            log.info(f"[MISSING] {label}: {e}")
            continue
        log.info(f"Summarising {label}: {len(dates)} months ({dates[0][0]}-{dates[-1][0]})")
        summaries = summarize_temperature(stack) if fn == "temp" else summarize_precipitation(stack, dates)
        for name, arr in summaries.items():
            out = reproject_to_grid(arr.astype("float32"), profile["transform"], profile["crs"], np.nan,
                                    grid, Resampling.bilinear, nodata)
            out[np.isnan(out)] = nodata
            write_layer(out_dir / f"{name}.tif", out, grid, nodata)
            log.info(f"  aligned -> {name}.tif")

    # 2. static layers
    for layer in s.get("static_layers", []):
        src = cfg.path(layer["path"])
        if not src.exists():
            log.info(f"[MISSING] {layer['name']}: {src}")
            continue
        method = getattr(Resampling, layer.get("resampling", "bilinear"))
        align_file(src, out_dir / f"{layer['name']}.tif", grid, method, nodata)
        log.info(f"  aligned -> {layer['name']}.tif ({method.name})")

    # check
    shapes = set()
    for f in sorted(out_dir.glob("*.tif")):
        with rasterio.open(f) as r:
            shapes.add((r.width, r.height, tuple(r.transform)[:6], str(r.crs)))
    log.info(f"Done. {len(list(out_dir.glob('*.tif')))} layers in {out_dir}; "
             f"{'all on the same grid' if len(shapes) == 1 else 'WARNING: grids differ'}")

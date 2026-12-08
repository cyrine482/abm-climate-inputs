"""Reproject hourly GeoTIFFs from lat/lon (EPSG:4326) to UTM 32N (EPSG:32632) for GAMA.

Origin: t2m_projected.ipynb, s2tl_projected.ipynb, stl3_projected.ipynb
(the three notebooks were identical except for the variable name; they are now
one function called for each variable in reproject_utm.variables).

Nearest-neighbour: every output pixel takes the value of the ERA5-Land cell it
falls in, so no value is changed or interpolated. Each 0.1° cell (~9 x 11 km)
becomes a block of square pixels of size res_m. All inputs share one grid, so
the pixel mapping is computed once and reused (~1-3 ms per file).

Input : <tif_dir>/<var>/<year>/<var>_YYYYMMDD_HH.tif
Output: <tif_dir>/<var>_32632/<year>/<var>_YYYYMMDD_HH.tif   (same names)
Re-running skips files that already exist.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..utils import log


@dataclass
class PixelMapping:
    row: np.ndarray          # source row for each output pixel
    col: np.ndarray          # source col for each output pixel
    inside: np.ndarray       # output pixel falls inside the source grid
    profile: dict            # rasterio profile of the output grid
    cell_lats: np.ndarray    # source cell-centre latitudes (north -> south)
    cell_lons: np.ndarray    # source cell-centre longitudes

    def apply(self, cells: np.ndarray, nodata: float) -> np.ndarray:
        out = np.where(self.inside, cells[self.row, self.col], nodata)
        return np.where(np.isnan(out), nodata, out).astype("float32")


def build_mapping(template: Path, target_crs: str = "EPSG:32632", res_m: float = 1000,
                  nodata: float = -9999.0) -> PixelMapping:
    """For every output pixel, the (row, col) of the source cell it falls in."""
    import rasterio
    from pyproj import Transformer
    from rasterio.transform import from_origin

    with rasterio.open(template) as src:
        src_t, src_h, src_w = src.transform, src.height, src.width
        west, south, east, north = src.bounds

    to_utm = Transformer.from_crs("EPSG:4326", target_crs, always_xy=True)
    to_ll = Transformer.from_crs(target_crs, "EPSG:4326", always_xy=True)

    # output extent = UTM envelope of the source grid (densified edges)
    lons = np.r_[np.linspace(west, east, 50), np.full(50, east), np.linspace(east, west, 50), np.full(50, west)]
    lats = np.r_[np.full(50, north), np.linspace(north, south, 50), np.full(50, south), np.linspace(south, north, 50)]
    xs, ys = to_utm.transform(lons, lats)
    x0, x1 = np.floor(min(xs) / res_m) * res_m, np.ceil(max(xs) / res_m) * res_m
    y0, y1 = np.floor(min(ys) / res_m) * res_m, np.ceil(max(ys) / res_m) * res_m
    width, height = int(round((x1 - x0) / res_m)), int(round((y1 - y0) / res_m))

    # pixel centres -> lat/lon -> source row/col
    cx = x0 + (np.arange(width) + 0.5) * res_m
    cy = y1 - (np.arange(height) + 0.5) * res_m
    gx, gy = np.meshgrid(cx, cy)
    lon, lat = to_ll.transform(gx, gy)
    col = np.floor((lon - src_t.c) / src_t.a).astype(int)
    row = np.floor((lat - src_t.f) / src_t.e).astype(int)
    inside = (row >= 0) & (row < src_h) & (col >= 0) & (col < src_w)

    profile = dict(driver="GTiff", height=height, width=width, count=1, dtype="float32",
                   crs=target_crs, transform=from_origin(x0, y1, res_m, res_m),
                   nodata=nodata, compress="lzw")
    cell_lats = src_t.f + src_t.e * (np.arange(src_h) + 0.5)
    cell_lons = src_t.c + src_t.a * (np.arange(src_w) + 0.5)
    return PixelMapping(np.where(inside, row, 0), np.where(inside, col, 0), inside, profile, cell_lats, cell_lons)


def convert(src_path: Path, dst_path: Path, mapping: PixelMapping) -> None:
    import rasterio

    with rasterio.open(src_path) as src:
        data = src.read(1).astype("float32")
        if src.nodata is not None:
            data[data == src.nodata] = np.nan
    with rasterio.open(dst_path, "w", **mapping.profile) as dst:
        dst.write(mapping.apply(data, mapping.profile["nodata"]), 1)


def reproject_variable(cfg, var: str) -> None:
    s = cfg.section("reproject_utm")
    reg = cfg.section("region")
    tif_dir = cfg.path(s["tif_dir"])
    in_dir, out_dir = tif_dir / var, tif_dir / f"{var}_32632"
    years = range(int(s["start_year"]), int(s["end_year"]) + 1)
    files = [f for y in years for f in sorted((in_dir / str(y)).glob(f"{var}_*.tif"))]
    if not files:
        log.info(f"{var}: no GeoTIFFs found in {in_dir}, skipped")
        return

    mapping = build_mapping(files[0], reg["target_crs"], float(reg["res_m"]), float(reg["nodata"]))
    log.info(f"{var}: {len(files)} files; output grid {mapping.profile['width']} x "
             f"{mapping.profile['height']} pixels of {reg['res_m']} m in {reg['target_crs']}")
    todo = []
    for f in files:
        dst = out_dir / f.parent.name / f.name
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            todo.append((f, dst))
    log.info(f"{var}: {len(files) - len(todo)} already done, {len(todo)} to convert")

    with ThreadPoolExecutor(max_workers=cfg.threads) as pool:
        for i, _ in enumerate(pool.map(lambda p: convert(*p, mapping), todo), 1):
            if i % 5000 == 0 or i == len(todo):
                log.info(f"  {var}: {i}/{len(todo)}")
    log.info(f"{var}: done -> {out_dir}")


def run(cfg) -> None:
    for var in cfg.section("reproject_utm")["variables"]:
        reproject_variable(cfg, var)

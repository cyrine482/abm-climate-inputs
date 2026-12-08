"""Shared helpers: logging, NetCDF harmonisation, GeoTIFF writing, region geometry."""

from __future__ import annotations

import calendar
import logging
import sys
import zipfile
from pathlib import Path

import numpy as np

# CDS long variable names -> short names found inside the NetCDF files
CDS_SHORT_NAMES = {
    "2m_temperature": "t2m",
    "soil_temperature_level_1": "stl1",
    "soil_temperature_level_2": "stl2",
    "soil_temperature_level_3": "stl3",
    "soil_temperature_level_4": "stl4",
    "2m_dewpoint_temperature": "d2m",
    "volumetric_soil_water_layer_1": "swvl1",
    "volumetric_soil_water_layer_2": "swvl2",
    "volumetric_soil_water_layer_3": "swvl3",
    "total_precipitation": "tp",
    "10m_u_component_of_wind": "u10",
    "10m_v_component_of_wind": "v10",
}
TEMPERATURE_VARS = {"t2m", "stl1", "stl2", "stl3", "stl4", "d2m"}


def get_logger(name: str = "climpipe") -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


log = get_logger()


def short_name(cds_name: str) -> str:
    return CDS_SHORT_NAMES.get(cds_name, cds_name)


def month_hours(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1] * 24


# ------------------------------------------------------------------ NetCDF
def standardise(ds, sort_latlon: bool = True):
    """Harmonise names across old/new CDS NetCDF formats (valid_time, expver, number)."""
    if "valid_time" in ds.dims or "valid_time" in ds.coords:
        ds = ds.rename({"valid_time": "time"})
    if "lat" in ds.dims:
        ds = ds.rename({"lat": "latitude", "lon": "longitude"})
    for extra in ("number", "expver"):
        if extra in ds.coords and extra not in ds.dims:
            ds = ds.drop_vars(extra)
    if "expver" in ds.dims:  # rare: merge ERA5T / final versions
        ds = ds.max("expver")
    if sort_latlon and "latitude" in ds.dims:
        ds = ds.sortby("latitude", ascending=False).sortby("longitude")
    return ds


def save_cds_result(tmp: Path, stem: Path) -> Path:
    """CDS returns a zip when it splits instantaneous / accumulated variables.

    zip  -> extracted into folder <stem>/
    else -> renamed to <stem>.nc
    """
    if zipfile.is_zipfile(tmp):
        stem.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp) as z:
            z.extractall(stem)
        tmp.unlink()
        return stem
    out = stem.with_suffix(".nc")
    tmp.replace(out)
    return out


def month_files(stem: Path) -> list[Path]:
    """NetCDF files of one month saved by save_cds_result (single file or folder)."""
    single = stem.with_suffix(".nc")
    if single.exists():
        return [single]
    if stem.is_dir():
        return sorted(stem.glob("*.nc"))
    return []


# ----------------------------------------------------------------- GeoTIFF
def write_tif(path: Path, array: np.ndarray, transform, crs: str, nodata: float = -9999.0,
              dtype: str = "float32") -> None:
    import rasterio

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.where(np.isnan(array), nodata, array) if np.issubdtype(array.dtype, np.floating) else array
    with rasterio.open(
        path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1,
        dtype=dtype, crs=crs, transform=transform, nodata=nodata, compress="lzw",
    ) as dst:
        dst.write(arr.astype(dtype), 1)


# ------------------------------------------------------------------ region
def region_geometry(cfg):
    """Return (bbox_wgs84 tuple, shapely geometry or None) for the configured region."""
    reg = cfg.section("region")
    boundary = reg.get("boundary")
    if boundary:
        bpath = cfg.path(boundary)
        if bpath.exists():
            import geopandas as gpd

            gdf = gpd.read_file(bpath).to_crs(epsg=4326)
            geom = gdf.geometry.union_all() if hasattr(gdf.geometry, "union_all") else gdf.geometry.unary_union
            return tuple(float(v) for v in gdf.total_bounds), geom
        log.info(f"Boundary file not found ({bpath}); using bbox_wgs84 instead.")
    return tuple(reg["bbox_wgs84"]), None

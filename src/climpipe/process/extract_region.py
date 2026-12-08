"""Extract the region (Sidi Bouzid) from the monthly ERA5-Land Tunisia files and write
one GeoTIFF per variable per hour on the native 0.1° grid (EPSG:4326, no resampling).

Origin: Extract_sidi_bouzid_t2m_tifs.ipynb

Input : <extract_region.in_dir>/<year>/era5land_tunisia_<year>_<month>.nc
Output: <extract_region.out_dir>/
            nc/<year>/era5land_sidibouzid_<year>_<month>.nc   (small subset, °C)
            tif/<var>/<year>/<var>_YYYYMMDD_HH.tif

Values in °C. Timestamps in file names are UTC (Tunisia = UTC+1).
Re-running is safe: months whose TIFs already exist are skipped.
Change vs. the notebook: variables missing from a file are skipped with a
message instead of making the whole month fail.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..utils import TEMPERATURE_VARS, log, region_geometry, standardise, write_tif

RES = 0.1  # ERA5-Land grid spacing (degrees)


def subset(ds, bbox, buffer_cells: int = 1):
    lon_min, lat_min, lon_max, lat_max = bbox
    pad = buffer_cells * RES
    return ds.sel(latitude=slice(lat_max + pad, lat_min - pad),  # latitude descending
                  longitude=slice(lon_min - pad, lon_max + pad))


def grid_transform(lats, lons):
    """Affine transform from cell-centre coordinates (north-up grid)."""
    from rasterio.transform import from_origin

    return from_origin(float(lons[0]) - RES / 2, float(lats[0]) + RES / 2, RES, RES)


def build_mask(lats, lons, geometry):
    """True where the cell touches the polygon."""
    from rasterio.features import geometry_mask

    return geometry_mask([geometry], out_shape=(len(lats), len(lons)),
                         transform=grid_transform(lats, lons), invert=True, all_touched=True)


def month_done(tif_root: Path, variables, year, month, n_hours) -> bool:
    for var in variables:
        folder = tif_root / var / str(year)
        if not folder.exists() or len(list(folder.glob(f"{var}_{year}{month:02d}*.tif"))) < n_hours:
            return False
    return True


def process_file(nc_path: Path, out_dir: Path, variables, bbox, geometry, buffer_cells, mask_outside, nodata):
    import pandas as pd
    import xarray as xr

    with xr.open_dataset(nc_path) as raw:
        ds = subset(standardise(raw), bbox, buffer_cells)
        present = [v for v in variables if v in ds.data_vars]
        missing = [v for v in variables if v not in ds.data_vars]
        if not present:
            return f"{nc_path.name}: none of {variables} in file, skipped"
        ds = ds[present].load()

    times = pd.DatetimeIndex(ds.time.values)
    year, month = times[0].year, times[0].month
    if month_done(out_dir / "tif", present, year, month, len(times)):
        return f"{year}-{month:02d}: already done, skipped"

    for var in present:
        if var in TEMPERATURE_VARS:
            ds[var] = ds[var] - 273.15  # Kelvin -> °C
            ds[var].attrs["units"] = "degC"

    lats, lons = ds.latitude.values, ds.longitude.values
    transform = grid_transform(lats, lons)
    mask = build_mask(lats, lons, geometry) if (mask_outside and geometry is not None) else None

    nc_out = out_dir / "nc" / str(year) / f"era5land_sidibouzid_{year}_{month:02d}.nc"
    nc_out.parent.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(nc_out)

    for var in present:
        data = ds[var].values  # (time, lat, lon)
        for i, t in enumerate(times):
            arr = data[i]
            if mask is not None:
                arr = np.where(mask, arr, np.nan)
            write_tif(out_dir / "tif" / var / str(year) / f"{var}_{t:%Y%m%d_%H}.tif",
                      arr, transform, "EPSG:4326", nodata)
    note = f" (not in file: {missing})" if missing else ""
    return f"{year}-{month:02d}: {len(times)} hours x {len(present)} variables, grid {len(lats)}x{len(lons)}{note}"


def run(cfg) -> None:
    s = cfg.section("extract_region")
    reg = cfg.section("region")
    in_dir, out_dir = cfg.path(s["in_dir"]), cfg.path(s["out_dir"])
    bbox, geometry = region_geometry(cfg)
    log.info(f"Extent (EPSG:4326): lon {bbox[0]:.2f}-{bbox[2]:.2f}, lat {bbox[1]:.2f}-{bbox[3]:.2f}")

    files = sorted(in_dir.glob("*/era5land_tunisia_*.nc"))
    if not files:
        raise SystemExit(f"No input files found in {in_dir}")
    log.info(f"{len(files)} monthly files found")
    for f in files:
        try:
            log.info(process_file(f, out_dir, s["variables"], bbox, geometry, int(reg.get("buffer_cells", 1)),
                                  bool(reg.get("mask_outside_polygon", False)), float(reg["nodata"])))
        except Exception as err:
            log.info(f"{f.name}: FAILED ({err})")

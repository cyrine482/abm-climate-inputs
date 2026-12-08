"""Monthly ERA5-Land means (t2m, total precipitation) for Tunisia + monthly GeoTIFFs.

Origin: the download part of Bioclimatic_map_of_tunisia__era5.ipynb, extended
to several years. It also writes the monthly GeoTIFFs that the "align layers"
step expects (this replaces the earlier monthly CHIRPS/ERA5 download script,
which was not among the uploaded notebooks):

    <tif_dir>/ERA5Land_temp_YYYY_MM.tif     mean 2 m temperature, °C
    <tif_dir>/ERA5Land_precip_YYYY_MM.tif   monthly precipitation total, mm

To use CHIRPS for precipitation instead, run the "gee-chirps-monthly" step and
point align.precip_pattern at the CHIRPS files.
"""

from __future__ import annotations

from ..utils import log, standardise, write_tif

DATASET = "reanalysis-era5-land-monthly-means"


def download(cfg) -> None:
    import cdsapi

    s = cfg.section("era5land_monthly")
    out = cfg.path(s["out_file"])
    out.parent.mkdir(parents=True, exist_ok=True)
    years = [str(y) for y in range(int(s["start_year"]), int(s["end_year"]) + 1)]
    if out.exists():
        import xarray as xr

        with xr.open_dataset(out) as ds:
            ds = standardise(ds)
            have = sorted({str(t)[:4] for t in ds.time.values})
        if all(y in have for y in years):
            log.info(f"[cached] {out} already covers {years[0]}-{years[-1]}")
            return
        log.info(f"{out} covers {have[0]}-{have[-1]}; downloading again for {years[0]}-{years[-1]}")

    log.info(f"Requesting ERA5-Land monthly means {years[0]}-{years[-1]} ...")
    tmp = out.with_suffix(".part")
    cdsapi.Client().retrieve(
        DATASET,
        {
            "product_type": ["monthly_averaged_reanalysis"],
            "variable": ["2m_temperature", "total_precipitation"],
            "year": years,
            "month": [f"{m:02d}" for m in range(1, 13)],
            "time": ["00:00"],
            "area": cfg["region"]["tunisia_area"],
            "data_format": "netcdf",
            "download_format": "unarchived",
        },
        str(tmp),
    )
    tmp.replace(out)
    log.info(f"Saved {out}")


def open_monthly(cfg):
    """Monthly dataset with t2m (°C) and tp_mm (monthly total, mm)."""
    import pandas as pd
    import xarray as xr

    s = cfg.section("era5land_monthly")
    ds = standardise(xr.open_dataset(cfg.path(s["out_file"])))
    ds = ds.sel(time=slice(f"{s['start_year']}-01-01", f"{s['end_year']}-12-31"))
    times = pd.DatetimeIndex(ds.time.values)
    # monthly-mean tp is metres per day -> multiply by the real number of days (leap years ok)
    days = xr.DataArray(times.days_in_month.values, dims="time", coords={"time": ds.time})
    ds["tp_mm"] = ds["tp"] * 1000.0 * days
    ds["t2m"] = ds["t2m"] - 273.15
    return ds


def write_monthly_tifs(cfg) -> None:
    import pandas as pd
    from rasterio.transform import from_origin

    s = cfg.section("era5land_monthly")
    tif_dir = cfg.path(s["tif_dir"])
    nodata = float(cfg["region"]["nodata"])
    ds = open_monthly(cfg)
    lats, lons = ds.latitude.values, ds.longitude.values
    res = abs(float(lons[1] - lons[0]))
    transform = from_origin(float(lons[0]) - res / 2, float(lats[0]) + res / 2, res, res)
    n = 0
    for i, t in enumerate(pd.DatetimeIndex(ds.time.values)):
        write_tif(tif_dir / f"ERA5Land_temp_{t:%Y_%m}.tif", ds["t2m"].values[i].astype("float32"),
                  transform, "EPSG:4326", nodata)
        write_tif(tif_dir / f"ERA5Land_precip_{t:%Y_%m}.tif", ds["tp_mm"].values[i].astype("float32"),
                  transform, "EPSG:4326", nodata)
        n += 1
    log.info(f"Wrote {n} months x 2 variables to {tif_dir}")


def run(cfg) -> None:
    download(cfg)
    write_monthly_tifs(cfg)

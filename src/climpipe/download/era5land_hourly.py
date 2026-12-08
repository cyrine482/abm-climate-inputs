"""Download hourly ERA5-Land temperature variables (t2m, stl2, stl3) for Tunisia.

Origin: ERA_Temeprature_download.ipynb

One NetCDF file per month:  <out_dir>/<year>/era5land_tunisia_<year>_<month>.nc
Stop and restart at any time: months already downloaded (and valid) are skipped.

FIX vs. the notebook: the validity check used to require t2m, stl2 AND stl3 in
every file, even when only stl2 was requested -> every new file was judged
"invalid", re-downloaded 5 times and reported FAILED. It now checks exactly the
variables you request.

Tip: request all the variables you need in one run. A file that already holds
them is skipped; a file missing one of them is downloaded again (overwritten).
"""

from __future__ import annotations

import datetime as dt
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from ..utils import log, short_name

DATASET = "reanalysis-era5-land"
HOURS = [f"{h:02d}:00" for h in range(24)]
DAYS = [f"{d:02d}" for d in range(1, 32)]  # CDS ignores days that don't exist


def months_to_download(start_year: int, end_year: int, lag_days: int = 10, today: dt.date | None = None):
    """All (year, month) pairs up to the last fully available month (ERA5-Land lags ~5 days)."""
    today = today or dt.date.today()
    last = today - dt.timedelta(days=lag_days)
    for year in range(start_year, end_year + 1):
        for month in range(1, 13):
            if (year, month) > (last.year, last.month):
                return
            yield year, month


def target_path(out_dir: Path, year: int, month: int) -> Path:
    return out_dir / str(year) / f"era5land_tunisia_{year}_{month:02d}.nc"


def is_valid(path: Path, short_names: list[str]) -> bool:
    """True if the file exists and contains every requested variable."""
    if not path.exists() or path.stat().st_size == 0:
        return False
    try:
        import xarray as xr

        with xr.open_dataset(path) as ds:
            return all(v in ds.data_vars for v in short_names)
    except Exception:
        return False


def download_month(year, month, out_dir, variables, area, max_retries=5):
    import cdsapi

    path = target_path(out_dir, year, month)
    shorts = [short_name(v) for v in variables]
    if is_valid(path, shorts):
        return f"{year}-{month:02d}: already there, skipped"

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    request = {
        "product_type": ["reanalysis"],
        "variable": variables,
        "year": [str(year)],
        "month": [f"{month:02d}"],
        "day": DAYS,
        "time": HOURS,
        "area": area,
        "data_format": "netcdf",
        "download_format": "unarchived",
    }
    client = cdsapi.Client(quiet=True, progress=False)
    for attempt in range(1, max_retries + 1):
        try:
            client.retrieve(DATASET, request, str(tmp))
            tmp.replace(path)
            if not is_valid(path, shorts):
                raise RuntimeError(f"downloaded file is missing one of {shorts}")
            return f"{year}-{month:02d}: done"
        except Exception as err:
            tmp.unlink(missing_ok=True)
            if attempt == max_retries:
                return f"{year}-{month:02d}: FAILED after {max_retries} tries ({err})"
            time.sleep(60 * attempt)  # wait longer after each failure


def run(cfg) -> None:
    s = cfg.section("era5land_hourly")
    out_dir = cfg.path(s["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    area = cfg["region"]["tunisia_area"]
    end = min(int(s["end_year"]), dt.date.today().year)
    jobs = list(months_to_download(int(s["start_year"]), end))
    log.info(f"{len(jobs)} months to check, variables {s['variables']}, saving to {out_dir}")

    failed = []
    with ThreadPoolExecutor(max_workers=int(s.get("parallel_requests", 3))) as pool:
        futures = {
            pool.submit(download_month, y, m, out_dir, s["variables"], area, int(s.get("max_retries", 5))): (y, m)
            for y, m in jobs
        }
        for fut in as_completed(futures):
            msg = fut.result()
            log.info(msg)
            if "FAILED" in msg:
                failed.append(futures[fut])

    if failed:
        log.info("Failed months (run the step again to retry): "
                 + ", ".join(f"{y}-{m:02d}" for y, m in sorted(failed)))
    else:
        log.info("All months downloaded.")

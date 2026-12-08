"""Download hourly ERA5 10 m wind (u10, v10) for Tunisia, one NetCDF per year.

Origin: era5_download_wind.ipynb

Output: <out_dir>/ERA5_Tunisia_wind_<year>.nc
Change vs. the notebook: years already downloaded are skipped (the notebook
downloaded everything again on each run), and the request uses the new CDS
keys (data_format / download_format).
"""

from __future__ import annotations

import time
from datetime import timedelta

from ..utils import log

DATASET = "reanalysis-era5-single-levels"


def run(cfg) -> None:
    import cdsapi

    s = cfg.section("era5_wind")
    out_dir = cfg.path(s["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    years = list(range(int(s["start_year"]), int(s["end_year"]) + 1))
    client = cdsapi.Client()

    log.info(f"ERA5 wind download {years[0]} -> {years[-1]} into {out_dir}")
    t_start, sizes = time.time(), []
    for i, year in enumerate(years, start=1):
        outfile = out_dir / f"ERA5_Tunisia_wind_{year}.nc"
        if outfile.exists() and outfile.stat().st_size > 0:
            log.info(f"[{i}/{len(years)}] {year}: already there, skipped")
            continue
        t0 = time.time()
        log.info(f"[{i}/{len(years)}] Downloading {year}...")
        tmp = outfile.with_suffix(".part")
        client.retrieve(
            DATASET,
            {
                "product_type": ["reanalysis"],
                "variable": s["variables"],
                "year": [str(year)],
                "month": [f"{m:02d}" for m in range(1, 13)],
                "day": [f"{d:02d}" for d in range(1, 32)],
                "time": [f"{h:02d}:00" for h in range(24)],
                "area": s.get("area", cfg["region"]["tunisia_area"]),
                "data_format": "netcdf",
                "download_format": "unarchived",
            },
            str(tmp),
        )
        tmp.replace(outfile)
        size_gb = outfile.stat().st_size / 1024**3
        sizes.append(size_gb)
        eta = (time.time() - t_start) / i * (len(years) - i)
        log.info(f"  {year} done: {size_gb:.2f} GB in {timedelta(seconds=int(time.time() - t0))}; "
                 f"ETA {timedelta(seconds=int(eta))}")
    log.info(f"Finished. Downloaded {sum(sizes):.2f} GB in {timedelta(seconds=int(time.time() - t_start))}.")

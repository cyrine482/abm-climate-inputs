"""Download hourly ERA5-Land humidity, soil moisture and rain for Tunisia (P. papatasi model).

Origin: data_moisture_doownload.ipynb

Variables: d2m (-> RH with your hourly t2m), swvl1 (0-7 cm), swvl2 (7-28 cm), tp.
Output: <out_dir>/YYYY_MM.nc  (or a folder YYYY_MM/ when CDS returns a zip).
December of the year before start_year is also downloaded: it is needed to
de-accumulate precipitation on 1 January.
Re-running skips months already downloaded.
"""

from __future__ import annotations

import calendar

from ..utils import log, month_files, save_cds_result

DATASET = "reanalysis-era5-land"


def months_to_fetch(start_year: int, end_year: int):
    yield start_year - 1, 12
    for y in range(start_year, end_year + 1):
        for m in range(1, 13):
            yield y, m


def run(cfg) -> None:
    import cdsapi

    s = cfg.section("era5land_moisture")
    raw_dir = cfg.path(s["out_dir"])
    raw_dir.mkdir(parents=True, exist_ok=True)
    area = cfg["region"]["tunisia_area"]
    client = cdsapi.Client()

    for y, m in months_to_fetch(int(s["start_year"]), int(s["end_year"])):
        stem = raw_dir / f"{y}_{m:02d}"
        if month_files(stem):
            log.info(f"{y}-{m:02d}: already downloaded, skipped")
            continue
        ndays = calendar.monthrange(y, m)[1]
        request = {
            "variable": s["variables"],
            "year": str(y),
            "month": f"{m:02d}",
            "day": [f"{d:02d}" for d in range(1, ndays + 1)],
            "time": [f"{h:02d}:00" for h in range(24)],
            "area": area,
            "data_format": "netcdf",
            "download_format": "unarchived",
        }
        tmp = stem.with_suffix(".part")
        log.info(f"Requesting {y}-{m:02d}...")
        try:
            client.retrieve(DATASET, request, str(tmp))
        except Exception as exc:  # keep going; re-run later to fill gaps
            log.info(f"  Failed {y}-{m:02d}: {exc}")
            tmp.unlink(missing_ok=True)
            continue
        save_cds_result(tmp, stem)
        log.info(f"  {y}-{m:02d}: done")

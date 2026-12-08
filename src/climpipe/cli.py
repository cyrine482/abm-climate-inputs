"""Command-line interface.

    python -m climpipe --list
    python -m climpipe extract-region
    python -m climpipe reproject-utm --set reproject_utm.variables=[t2m]
    python -m climpipe sdm --config path/to/other_config.yaml
"""

from __future__ import annotations

import argparse
import importlib
import sys
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    name: str
    target: str          # "module:function"
    group: str
    title: str
    section: str         # config section edited in the GUI
    needs: str = ""      # accounts / software needed


STEPS = [
    # downloads
    Step("download-era5land-hourly", "download.era5land_hourly:run", "Download", "ERA5-Land hourly temperature (t2m, stl2, stl3)", "era5land_hourly", "Copernicus CDS account"),
    Step("download-era5land-moisture", "download.era5land_moisture:run", "Download", "ERA5-Land hourly humidity, soil moisture, rain", "era5land_moisture", "Copernicus CDS account"),
    Step("download-era5-wind", "download.era5_wind:run", "Download", "ERA5 hourly 10 m wind (u10, v10)", "era5_wind", "Copernicus CDS account"),
    Step("download-era5land-monthly", "download.era5land_monthly:run", "Download", "ERA5-Land monthly means + monthly GeoTIFFs", "era5land_monthly", "Copernicus CDS account"),
    Step("gee-dsm", "download.gee:export_dsm", "Download", "Elevation (AW3D30 DSM) and slope -> Google Drive", "gee", "Google Earth Engine"),
    Step("gee-ndvi-sentinel", "download.gee:export_ndvi_sentinel", "Download", "Sentinel-2 dry-season NDVI -> Google Drive", "gee", "Google Earth Engine"),
    Step("gee-chirps-monthly", "download.gee:export_chirps_monthly", "Download", "CHIRPS monthly precipitation -> Google Drive", "gee", "Google Earth Engine"),
    Step("download-soil", "download.soil:run", "Download", "SoilGrids texture + ISRIC soil salinity", "soil"),
    # processing
    Step("extract-region", "process.extract_region:run", "Process", "Extract region -> hourly GeoTIFFs (EPSG:4326)", "extract_region"),
    Step("reproject-utm", "process.reproject_utm:run", "Process", "Hourly GeoTIFFs -> EPSG:32632 for GAMA", "reproject_utm"),
    Step("moisture-tifs", "process.moisture_tifs:run", "Process", "Moisture -> hourly rh / swvl1 / swvl2 / tp GeoTIFFs (EPSG:32632)", "moisture_tifs"),
    Step("wind-check", "process.wind:check", "Process", "Wind: check the yearly files (grid, hours, gaps)", "wind"),
    Step("wind-speed-dir", "process.wind:speed_dir", "Process", "Wind: speed and direction from u10 / v10", "wind"),
    Step("wind-tifs", "process.wind:tifs", "Process", "Wind: hourly speed / direction GeoTIFFs (EPSG:4326 + 32632)", "wind"),
    Step("wind-csv", "process.wind:to_csv", "Process", "Wind: hourly + daily CSV for GAMA", "wind"),
    Step("modis-check", "process.modis_ndvi:check_tiles", "Process", "MODIS NDVI: report missing tiles", "modis_ndvi"),
    Step("modis-clean", "process.modis_ndvi:clean", "Process", "MODIS NDVI: QA mask + reproject", "modis_ndvi", "GDAL with HDF4"),
    Step("modis-fill", "process.modis_ndvi:fill", "Process", "MODIS NDVI: fill gaps + Savitzky-Golay", "modis_ndvi"),
    Step("modis-mosaic", "process.modis_ndvi:mosaic", "Process", "MODIS NDVI: mosaic tiles + clip to Tunisia", "modis_ndvi"),
    Step("modis-netcdf", "process.modis_ndvi:to_netcdf", "Process", "MODIS HDF -> NetCDF (optional)", "modis_ndvi", "GDAL with HDF4"),
    Step("bioclimatic-map", "process.bioclimatic:run", "Process", "Emberger bioclimatic map of Tunisia", "bioclimatic", "Copernicus CDS account"),
    # layers & SDM
    Step("align-layers", "sdm.align:run", "Layers & SDM", "Align predictors on one grid", "align"),
    Step("sdm", "sdm.maxent:run", "Layers & SDM", "MaxEnt SDM for the reservoir species", "sdm"),
]
STEP_BY_NAME = {s.name: s for s in STEPS}


def resolve(step: Step):
    module, func = step.target.split(":")
    return getattr(importlib.import_module(f"climpipe.{module}"), func)


def main(argv=None) -> int:
    from .config import Config
    from .utils import log

    parser = argparse.ArgumentParser(prog="climpipe", description="Climate & environmental data pipeline")
    parser.add_argument("step", nargs="?", help="step to run (see --list)")
    parser.add_argument("--config", help="config file (default: config/config.yaml)")
    parser.add_argument("--set", action="append", metavar="SECTION.KEY=VALUE", help="override a config value")
    parser.add_argument("--list", action="store_true", help="list the available steps")
    args = parser.parse_args(argv)

    if args.list or not args.step:
        group = None
        for s in STEPS:
            if s.group != group:
                group = s.group
                print(f"\n{group}")
            print(f"  {s.name:28s} {s.title}" + (f"  [{s.needs}]" if s.needs else ""))
        return 0
    if args.step not in STEP_BY_NAME:
        parser.error(f"unknown step '{args.step}'. Use --list.")

    cfg = Config.load(args.config)
    cfg.apply_overrides(args.set)
    step = STEP_BY_NAME[args.step]
    log.info(f"▶ {step.name}: {step.title}")
    log.info(f"  config: {cfg.source}   data root: {cfg.data_root}")
    t0 = time.time()
    try:
        resolve(step)(cfg)
    except SystemExit as e:
        if e.code not in (None, 0):
            log.info(f"✖ stopped: {e.code}")
            return 1
    except Exception:
        import traceback

        traceback.print_exc(file=sys.stdout)
        log.info("✖ failed")
        return 1
    log.info(f"✔ finished in {time.time() - t0:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

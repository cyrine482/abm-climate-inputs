"""Google Earth Engine exports (results land in your Google Drive).

Origins:
  * elevation-tunisia_ggle_earthengine.ipynb      -> export_dsm()
  * download_ndvi_google_earth_sentinel.ipynb     -> export_ndvi_sentinel()
  * (new) monthly CHIRPS precipitation             -> export_chirps_monthly()

One-time setup:
    pip install earthengine-api
    earthengine authenticate
and put your Earth Engine / Cloud project ID in config: gee.project

When the exports are finished (https://code.earthengine.google.com/tasks),
download the files from Google Drive into <data_root>/raw/gee/ (DSM, NDVI)
or <data_root>/processed/monthly_tifs/CHIRPS/ (CHIRPS).
"""

from __future__ import annotations

from ..utils import log


def _init(cfg):
    import ee

    project = cfg.section("gee")["project"]
    try:
        ee.Initialize(project=project)
    except Exception:
        ee.Authenticate()
        ee.Initialize(project=project)
    return ee


def _tunisia(ee):
    return ee.FeatureCollection("FAO/GAUL/2015/level0").filter(ee.Filter.eq("ADM0_NAME", "Tunisia"))


def _sidi_bouzid(ee):
    """Sidi Bouzid governorate (loose GAUL name match, bounding-box fallback)."""
    gaul1 = ee.FeatureCollection("FAO/GAUL/2015/level1").filter(ee.Filter.eq("ADM0_NAME", "Tunisia"))
    sb = gaul1.filter(ee.Filter.stringContains("ADM1_NAME", "Sidi Bou"))
    if sb.size().getInfo() == 0:
        log.info("WARNING: no GAUL match for Sidi Bouzid - falling back to bounding box.")
        return ee.Geometry.Rectangle([9.0, 34.3, 10.2, 35.6])
    return sb.geometry()


def _export(ee, image, name, region, scale, folder, crs=None, max_pixels=1e13):
    params = dict(image=image, description=name, folder=folder, fileNamePrefix=name,
                  scale=scale, region=region, maxPixels=max_pixels)
    if crs:
        params["crs"] = crs
    task = ee.batch.Export.image.toDrive(**params)
    task.start()
    log.info(f"Started export: {name}")
    return task


def export_dsm(cfg) -> None:
    """AW3D30 DSM + slope for Tunisia, 30 m."""
    ee = _init(cfg)
    s = cfg.section("gee")
    tunisia = _tunisia(ee)
    dsm = ee.ImageCollection("JAXA/ALOS/AW3D30/V4_1").select("DSM").mosaic().clip(tunisia)
    slope = ee.Terrain.slope(dsm.setDefaultProjection(dsm.projection())).clip(tunisia)
    _export(ee, dsm, "Tunisia_DSM", tunisia.geometry(), s.get("dsm_scale_m", 30), s["drive_folder"])
    _export(ee, slope, "Tunisia_Slope", tunisia.geometry(), s.get("dsm_scale_m", 30), s["drive_folder"])
    log.info(f"Check Google Drive > {s['drive_folder']}; then copy the files to raw/gee/.")


def export_ndvi_sentinel(cfg) -> None:
    """Sentinel-2 dry-season NDVI composite for Sidi Bouzid (mean + interannual std).

    Why a dry-season composite: NDVI is used as a vegetation-STRUCTURE proxy.
    In July-September annual crops and ephemeral grasses have senesced, so the
    remaining greenness is mostly perennial (chenopod shrubs, Retama, Ziziphus).
    3 recent years smooth out one unusually wet/dry year.
    """
    ee = _init(cfg)
    s = cfg.section("gee")
    aoi = _sidi_bouzid(ee)
    m0, m1 = s.get("ndvi_dry_season_months", [7, 9])

    def mask_clouds(img):
        qa = img.select("QA60")
        mask = qa.bitwiseAnd(1 << 10).eq(0).And(qa.bitwiseAnd(1 << 11).eq(0))
        return img.updateMask(mask)

    def add_ndvi(img):
        return img.addBands(img.normalizedDifference(["B8", "B4"]).rename("NDVI"))

    yearly = []
    for year in s["ndvi_years"]:
        start = ee.Date.fromYMD(int(year), int(m0), 1)
        end = ee.Date.fromYMD(int(year), int(m1), 1).advance(1, "month")
        col = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
               .filterBounds(aoi).filterDate(start, end)
               .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", s.get("ndvi_cloud_cover_max", 40)))
               .map(mask_clouds).map(add_ndvi).select("NDVI"))
        yearly.append(col.mean().set("year", int(year)))
    ic = ee.ImageCollection.fromImages(yearly)
    mean = ic.mean().rename("ndvi_dryseason_mean").clip(aoi)
    std = ic.reduce(ee.Reducer.stdDev()).rename("ndvi_dryseason_stability").clip(aoi)
    scale = s.get("ndvi_scale_m", 10)
    _export(ee, mean, "ndvi_dryseason_mean", aoi, scale, s["drive_folder"], crs="EPSG:4326", max_pixels=1e9)
    _export(ee, std, "ndvi_dryseason_stability", aoi, scale, s["drive_folder"], crs="EPSG:4326", max_pixels=1e9)
    log.info("Monitor at https://code.earthengine.google.com/tasks ; then copy both files to raw/gee/.")


def export_chirps_monthly(cfg) -> None:
    """Monthly CHIRPS precipitation totals (mm) for Sidi Bouzid, one export per month."""
    ee = _init(cfg)
    s = cfg.section("gee")
    aoi = _sidi_bouzid(ee)
    daily = ee.ImageCollection("UCSB-CHG/CHIRPS/DAILY").select("precipitation")
    n = 0
    for year in range(int(s["chirps_start_year"]), int(s["chirps_end_year"]) + 1):
        for month in range(1, 13):
            start = ee.Date.fromYMD(year, month, 1)
            img = daily.filterDate(start, start.advance(1, "month")).sum().clip(aoi).toFloat()
            _export(ee, img, f"CHIRPS_precip_{year}_{month:02d}", aoi, s.get("chirps_scale_m", 5000),
                    s["drive_folder"], crs="EPSG:4326", max_pixels=1e9)
            n += 1
    log.info(f"{n} CHIRPS exports started. Copy them to processed/monthly_tifs/CHIRPS/ and set "
             "align.precip_pattern: processed/monthly_tifs/CHIRPS/CHIRPS_precip_*.tif")

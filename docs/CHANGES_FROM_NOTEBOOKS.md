# What changed compared with the original notebooks

All 24 original notebooks are kept, unchanged except for cleared outputs, in
[`notebooks/original/`](../notebooks/original). Their code now lives in the
`climpipe` package. Each step can be run from the GUI or from the command line.

## Notebook → step

| Original notebook | Module | Step(s) |
|---|---|---|
| ERA_Temeprature_download | `download/era5land_hourly.py` | `download-era5land-hourly` |
| data_moisture_doownload | `download/era5land_moisture.py` | `download-era5land-moisture` |
| era5_download_wind | `download/era5_wind.py` | `download-era5-wind` |
| Bioclimatic_map_of_tunisia__era5 (download part) | `download/era5land_monthly.py` | `download-era5land-monthly` |
| elevation-tunisia_ggle_earthengine | `download/gee.py` | `gee-dsm` |
| download_ndvi_google_earth_sentinel | `download/gee.py` | `gee-ndvi-sentinel` |
| *(new: the monthly CHIRPS/ERA5 script was not uploaded)* | `download/gee.py`, `download/era5land_monthly.py` | `gee-chirps-monthly`, `download-era5land-monthly` |
| Soil_data_download | `download/soil.py` | `download-soil` |
| wind_analysis, verify_clipped_wind_data | `process/wind.py` | `wind-check` |
| retransform | `process/wind.py` | `wind-speed-dir` |
| Cpmuting_speed_and_direction, verifying_the_projection | `process/wind.py` | `wind-tifs` (checks: Explore → Raster viewer) |
| transform_wind_nc_csv | `process/wind.py` | `wind-csv` |
| Extract_sidi_bouzid_t2m_tifs | `process/extract_region.py` | `extract-region` |
| t2m_projected, s2tl_projected, stl3_projected | `process/reproject_utm.py` | `reproject-utm` |
| moisture_to_tif_32632 | `process/moisture_tifs.py` | `moisture-tifs` |
| hdf_check, hdf_ndvi_server | `process/modis_ndvi.py` | `modis-check`, `modis-clean`, `modis-fill`, `modis-mosaic` |
| HDFtoNetcdf | `process/modis_ndvi.py` | `modis-netcdf` |
| Bioclimatic_map_of_tunisia__era5 | `process/bioclimatic.py` | `bioclimatic-map` |
| aligned_climate_layers | `sdm/align.py` | `align-layers` |
| SDM, sdm_with_qml_output | `sdm/maxent.py`, `sdm/qgis_style.py` | `sdm` |

## Bugs fixed

1. **Temperature download always "FAILED"** (ERA_Temeprature_download). The validity check required
   `t2m`, `stl2` and `stl3` in every file, but only `stl2` was requested. Every new file was judged
   invalid, downloaded 5 times and reported as failed. The check now uses the requested variables.
2. **MODIS fill value leaked into the "clean" NDVI** (hdf_check / hdf_ndvi_server). `(A<=1)*B`
   also keeps pixel reliability **−1 = fill/no data**, so NDVI −3000 passed the mask. Only the
   reliability values listed in `keep_reliability` (default 0, 1) are kept now.
3. **Aligned layers were not on one grid** (aligned_climate_layers). Each layer got its own
   grid from its own bounds. All layers now share one grid (the region in EPSG:32632, snapped to
   `res_m`). Outside-data pixels are nodata instead of 0.
4. **Land cover used as a continuous variable in MaxEnt** (SDM). WorldCover classes are codes,
   not quantities. Land cover is now passed as a categorical feature.
5. **Soil layers expected but never produced** (SDM.ipynb wanted `*_aligned.tif` soil files). Soil
   is now part of `align-layers`. Add the soil names to `sdm.predictors` to use them.
6. **HDFtoNetcdf used the 500 m product's subdataset name** (`MOD_Grid_16DAY_500m:NDVI`), which
   does not exist in MOD13Q1. It now uses the 250 m subdataset.
7. **Windows `gdalwarp` crash** (MOD13Q1.A2001257). The QA masking and reprojection now use the
   GDAL Python API with an in-memory intermediate, not a shared `TEMP_CLEAN.tif`. A failing file
   is logged and the run continues.
8. **Partial-dependence plot crashed** on float32 data (elapid). The data is now cast to float64.

## Improvements

* **Wind:**
  * GeoTIFF names now carry the UTC date and hour (`wind_speed_YYYYMMDD_HH.tif` in `<year>/`
    folders) instead of `hour_0001`, which lost the date. `name_style: index` keeps the old names
    for GAMA code that already reads them.
  * The UTM GeoTIFFs can use exactly the `t2m_32632` grid (`utm_grid: t2m`), so wind,
    temperature and moisture line up in GAMA. They use nearest neighbour only, because
    averaging angles is wrong (350° and 10° do not average to 180°).
  * The all-years merge only reads `ERA5_Tunisia_wind_*.nc`. With the old `*.nc` pattern, a
    re-run also read its own `era5_wind_allyears.nc` and the `speed_dir_*` files.
  * Daily CSV: `speed` is the speed of the daily-mean vector (as before), which is lower than the
    real mean wind when the direction changes during the day. `speed_mean` (mean of the hourly
    speeds) and `dir` are added. The hourly CSV keeps exactly `time, u10, v10` for GAMA.

* **NDVI gap filling is ~140× faster.** It is the same linear interpolation + Savitzky–Golay
  filter, vectorised over whole chunks. A test checks the result is identical to the notebook's
  per-pixel version. About 3,084 min per tile becomes ~20 min.
* **Emberger map:** multi-year climatology (not a single year), real month lengths (leap years),
  and Q and zones are also written as GeoTIFFs. Optional `method: hourly` computes M and m from true
  daily max/min, which is Emberger's definition. The notebook used warmest/coldest *monthly mean*
  temperatures, which shrinks M − m and makes zones look wetter.
* **Resampling:** fine → 1 km layers (NDVI 10 m, DSM 30 m, soil 250 m) use `average` instead of
  `bilinear`, which only samples 4 source pixels.
* **SDM:** reproducible background (`random_seed`), optional thinning to one presence per
  pixel, a report of presences dropped on nodata, and `sdm_summary.csv`.
* **Downloads:** the wind download skips finished years and uses the new CDS request keys.
* **One config file** replaces the hard-coded `C:/Users/...` and `/omics/homes/...` paths, so the
  same code runs on Windows and on the server.
* `extract-region` skips variables missing from a file instead of failing the whole month.

## Things to check in the data (not changed)

* `sidi_bouzid_occurrence_for_SDM.csv`:
  * Fichet-Calvet 2003 / 1999 (35.46, 9.36) is described as *"40 km south of Sidi Bouzid"*, but
    35.46° N is ~45 km **north** of Sidi Bouzid town (35.04° N).
  * Ouled Mhamed (Ghawar 2011) is 35.525° N, while the note says it was cross-checked against
    N35°52′ (= 35.87° N).
  * The Ettouila latitude is already flagged in the file.
  * Several rows share coordinates (Rmilia/Fayedh, paired dumpsite/chenopod rows). With
    `thin_to_one_per_cell: true` they count once.
* *Meriones shawi* has 7 points and a LOO-AUC of 0.41 with your real layers (below 0.5 = worse than
  random). Treat that map as exploratory.

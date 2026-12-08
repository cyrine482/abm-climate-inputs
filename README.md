# Climate & environmental data pipeline — Tunisia 🌍

Prepares climate and environmental data for **vector-borne disease models** in Tunisia
(Sidi Bouzid case study, zoonotic cutaneous leishmaniasis). It does three things:

* **GAMA agent-based models:** hourly GeoTIFFs in **EPSG:32632**: air and soil temperature
  (t2m, stl2, stl3), relative humidity, soil moisture, hourly rain and wind speed/direction,
  all on one 1 km grid, plus a wind CSV.
* **Bioclimatic map:** the Emberger classification of Tunisia from ERA5-Land.
* **Species distribution models:** MaxEnt models for the reservoirs *Psammomys obesus* and
  *Meriones shawi*. Outputs are a GeoTIFF, a QGIS style (`.qml`) and a map.

It comes with a **graphical interface** (Streamlit), a **command-line interface**, tests and CI.

| Home | Explore outputs |
|---|---|
| ![home](docs/screenshot_home.png) | ![time series](docs/screenshot_timeseries.png) |

---

## 1. Installation (once)

**Recommended: conda.** It installs GDAL with the HDF4 driver needed for MODIS and avoids the
pip/conda conflicts.

```bash
git clone https://github.com/<your-account>/climate-data-pipeline-tunisia.git
cd climate-data-pipeline-tunisia
conda env create -f environment.yml
conda activate climpipe
```

Without conda: `pip install -r requirements.txt`. Everything works except `modis-clean` and
`modis-netcdf`, which need GDAL/HDF4.

### Accounts

| Data | What to do |
|---|---|
| ERA5 / ERA5-Land (Copernicus CDS) | Create an account at <https://cds.climate.copernicus.eu>, accept the ERA5-Land licence, and create `~/.cdsapirc` (Windows: `C:\Users\<you>\.cdsapirc`) with `url: https://cds.climate.copernicus.eu/api` and `key: <your token>` |
| DSM, Sentinel-2 NDVI, CHIRPS (Google Earth Engine) | `earthengine authenticate`, then set `gee.project` in the config |
| SoilGrids, ISRIC salinity, GADM | no account needed |

## 2. Start the graphical interface

```bash
streamlit run app/Home.py
```

On Windows you can also double-click **`run_app.bat`**. The interface opens in your browser and has
five pages:

| Page | What you do there |
|---|---|
| **Home** | Pipeline diagram, data status, project and region settings, full YAML editor |
| **Download** | ERA5-Land hourly / moisture / monthly, ERA5 wind, Earth Engine exports, soil |
| **Process** | Region extraction, reprojection to EPSG:32632, moisture GeoTIFFs, wind (speed, direction, CSV), MODIS NDVI, bioclimatic map |
| **Layers & SDM** | Align all predictors on one grid; run MaxEnt |
| **Explore outputs** | Raster viewer, hourly time series at a point (CSV export), figures, occurrence map |

Each step has a **"What this does"** panel, editable **settings**, and a **Run** button. The log
streams live and is also saved in `data/logs/`.

## 3. Configuration

On first start, `config/config.example.yaml` is copied to `config/config.yaml`. That file is
git-ignored, so your paths and project IDs stay private. The most important setting:

```yaml
project:
  data_root: ../data      # or e.g. C:/Users/Cyrine/Documents/climate_data
```

Every other path is relative to `data_root`. If your existing data are already organised
differently, point the paths of each step at your folders.

## 4. Command line (long runs, servers)

```bash
python -m climpipe --list                         # all steps
python -m climpipe download-era5land-hourly
python -m climpipe extract-region
python -m climpipe reproject-utm --set reproject_utm.variables=[t2m,stl2]
python -m climpipe sdm --config config/other.yaml
```

The GUI runs exactly these commands. For decades of hourly data, the terminal (or `nohup` / `screen`
on the server) is more comfortable than keeping a browser tab open.

## 5. Steps

| Group | Step | Output |
|---|---|---|
| Download | `download-era5land-hourly` | `raw/era5land_tunisia/<year>/era5land_tunisia_YYYY_MM.nc` |
| | `download-era5land-moisture` | `raw/era5land_moisture/YYYY_MM.nc` |
| | `download-era5-wind` | `raw/era5_wind/ERA5_Tunisia_wind_YYYY.nc` |
| | `download-era5land-monthly` | monthly NetCDF + `processed/monthly_tifs/ERA5Land_{temp,precip}_YYYY_MM.tif` |
| | `gee-dsm`, `gee-ndvi-sentinel`, `gee-chirps-monthly` | exports to Google Drive → copy into `raw/gee/` |
| | `download-soil` | `raw/soil/` clay, sand, silt, salinity |
| Process | `extract-region` | `processed/sidi_bouzid/nc/…`, `tif/<var>/<year>/<var>_YYYYMMDD_HH.tif` (EPSG:4326, °C) |
| | `reproject-utm` | `tif/<var>_32632/<year>/…` (nearest neighbour, values unchanged) |
| | `moisture-tifs` | `tif/{rh,swvl1,swvl2,tp}_32632/<year>/…` (same grid as t2m) |
| | `wind-check` → `wind-speed-dir` → `wind-tifs` | `processed/wind/` report, speed/direction NetCDF, `tif/{wind_speed,wind_dir}[_32632]/<year>/…` |
| | `wind-csv` | `processed/wind/era5_wind_hourly.csv` (time, u10, v10 for GAMA) + daily CSV |
| | `modis-check` → `modis-clean` → `modis-fill` → `modis-mosaic` | `processed/ndvi_modis/tunisia/NDVI_Tunisia_AYYYYDDD.tif` |
| | `bioclimatic-map` | `outputs/bioclimatic/` Q, zones (tif + shp), map |
| Layers & SDM | `align-layers` | `layers/aligned/*.tif`, all on one 1 km UTM grid |
| | `sdm` | `outputs/sdm/` suitability tif + qml + png + model + summary |

All file names are in **UTC** (Tunisia = UTC+1). Steps can be re-run safely: finished work is skipped.

## 6. Repository layout

```
├── app/                    graphical interface (Streamlit)
│   ├── Home.py
│   └── pages/              Download · Process · Layers & SDM · Explore outputs
├── src/climpipe/           the pipeline
│   ├── download/           ERA5, ERA5-Land, Earth Engine, soil
│   ├── process/            extraction, UTM, moisture, wind, MODIS NDVI, bioclimatic
│   ├── sdm/                alignment, MaxEnt, QGIS styles
│   ├── config.py · utils.py · cli.py
├── config/config.example.yaml
├── data/inputs/            occurrence CSV (+ your boundary / WorldCover files)
├── notebooks/original/     the original notebooks (reference)
├── tests/                  synthetic-data tests (no download needed)
├── docs/CHANGES_FROM_NOTEBOOKS.md
├── environment.yml · requirements.txt · pyproject.toml
└── run_app.bat · run_app.sh
```

## 7. Tests

```bash
pytest -q
```

The tests build a small synthetic ERA5-Land dataset and run the real steps on it: extraction,
UTM, moisture, monthly GeoTIFFs, alignment and SDM. They also run every GUI page. GitHub Actions
runs them on Linux and Windows at each push.

## 8. Putting the interface online (optional)

The app can be deployed from this GitHub repository on **Streamlit Community Cloud**
(<https://share.streamlit.io>, free), which gives you a public link. That is useful to show the
pipeline and the outputs. The downloads and hourly processing need your CDS / Earth Engine
credentials and hundreds of GB of disk, so run them on your own computer or the server.

## 9. What changed compared with the notebooks

See [docs/CHANGES_FROM_NOTEBOOKS.md](docs/CHANGES_FROM_NOTEBOOKS.md): the notebook → step mapping,
8 bug fixes (e.g. the temperature-download check, the MODIS fill value, the layer grid, categorical
land cover), the ~140× faster NDVI gap filling, and points to check in the occurrence data.

## Citation

Chenaoui C. (2026). *Climate & environmental data pipeline for vector-borne disease modelling in
Tunisia* (v1.0.0). Institut Pasteur de Tunis. https://github.com/<your-account>/climate-data-pipeline-tunisia

Data: ERA5 and ERA5-Land (Copernicus Climate Change Service), MODIS MOD13Q1 (NASA LP DAAC),
Sentinel-2 (ESA/Copernicus), ALOS AW3D30 (JAXA), CHIRPS (UCSB-CHG), SoilGrids and the Global Soil
Salinity Map (ISRIC), ESA WorldCover, GADM.

## License

MIT. See [LICENSE](LICENSE).

from ui import steps_page

steps_page(
    "Layers & SDM",
    "Put every predictor on **one 1 km grid** and fit **MaxEnt** species distribution models "
    "(elapid, leave-one-out AUC). Outputs: suitability GeoTIFF + QGIS style (.qml) + map PNG per species.\n\n"
    "Before `align-layers`: run `download-era5land-monthly` (climate), the Earth Engine exports (NDVI, DSM) "
    "and `download-soil`, and put the ESA WorldCover clip in `inputs/`.",
)

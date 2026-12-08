from ui import steps_page

steps_page(
    "Process",
    "Turn the raw files into model inputs: region extraction, reprojection to **EPSG:32632** for GAMA "
    "(nearest neighbour, values unchanged), humidity / soil moisture / hourly rain GeoTIFFs on the same grid, "
    "MODIS NDVI cleaning and gap filling, and the Emberger bioclimatic map.\n\n"
    "Order for GAMA inputs: `extract-region` → `reproject-utm` → `moisture-tifs` → wind "
    "(`wind-check` → `wind-speed-dir` → `wind-tifs`, and `wind-csv` for a single wind series).",
)

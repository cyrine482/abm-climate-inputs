from ui import steps_page

steps_page(
    "Download",
    "Get the raw data. ERA5 / ERA5-Land steps use the **Copernicus CDS API**; Earth Engine steps start "
    "**exports to your Google Drive** (copy the files into the data folder when they are finished). "
    "Every download can be stopped and restarted: what is already there is skipped.\n\n"
    "⏱ Hourly ERA5-Land for 35 years takes many hours. For such runs you can also use the terminal: "
    "`python -m climpipe download-era5land-hourly`.",
)

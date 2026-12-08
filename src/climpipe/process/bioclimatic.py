"""Bioclimatic map of Tunisia — Emberger classification from ERA5-Land.

Origin: Bioclimatic_map_of_tunisia__era5.ipynb

Q = 3.43 * P / (M - m)   (Stewart's form of Emberger's quotient)
    P = mean annual precipitation (mm)
    M = mean of the daily MAXIMUM temperatures of the warmest month (°C)
    m = mean of the daily MINIMUM temperatures of the coldest month (°C)

method: monthly_means  (as in the notebook) uses the warmest / coldest MONTHLY MEAN
        temperature for M and m. This shrinks M - m by roughly the daily
        temperature range, so Q is overestimated (zones look wetter).
method: hourly         uses the hourly ERA5-Land t2m files you already downloaded
        (era5land_hourly.out_dir) to compute true daily max/min, which matches
        Emberger's definition. Recommended when those files exist.

Changes vs. the notebook: multi-year climatology (era5land_monthly.start_year..end_year)
instead of one year, real month lengths (leap years), GeoTIFF of Q and zones
are also written, and outputs go to bioclimatic.out_dir.

Outputs: emberger_Q.tif, bioclimatic_zones.tif, bioclimatic_zones_era5.shp,
         tunisia_bioclimatic_map_era5.png
"""

from __future__ import annotations

import numpy as np

from ..utils import log

GADM_URL = "https://geodata.ucdavis.edu/gadm/gadm4.1/gpkg/gadm41_TUN.gpkg"

ZONES = [
    {"name": "Humid", "q_min": 100, "q_max": 9999, "color": "#1a7abf", "code": 5},
    {"name": "Subhumid", "q_min": 63, "q_max": 100, "color": "#6db56d", "code": 4},
    {"name": "Semi-arid", "q_min": 31, "q_max": 63, "color": "#f0c060", "code": 3},
    {"name": "Arid", "q_min": 10, "q_max": 31, "color": "#e07830", "code": 2},
    {"name": "Saharan", "q_min": 0, "q_max": 10, "color": "#c8a878", "code": 1},
]
CODE_TO_ZONE = {z["code"]: z for z in ZONES}
NAME_TO_COLOR = {z["name"]: z["color"] for z in ZONES}
ZONE_ORDER = ["Saharan", "Arid", "Semi-arid", "Subhumid", "Humid"]


def emberger_q(p_mm, m_max, m_min):
    denom = m_max - m_min
    denom = np.where(np.abs(denom) < 0.1, np.nan, denom)
    q = 3.43 * p_mm / denom
    return np.where(q < 0, np.nan, q)


def classify_zones(q: np.ndarray) -> np.ndarray:
    classified = np.zeros(q.shape, dtype="uint8")
    for zone in ZONES:
        classified[(q >= zone["q_min"]) & (q < zone["q_max"])] = zone["code"]
    classified[np.isnan(q)] = 0
    return classified


def tunisia_boundary(cache_dir):
    import geopandas as gpd
    import requests

    gpkg = cache_dir / "gadm41_TUN.gpkg"
    if not gpkg.exists():
        log.info("Downloading Tunisia boundary (GADM) ...")
        r = requests.get(GADM_URL, timeout=180)
        r.raise_for_status()
        gpkg.write_bytes(r.content)
    return gpd.read_file(gpkg).to_crs("EPSG:4326")


def hourly_extremes(cfg, years):
    """Climatological daily max / min t2m per calendar month (°C) from the hourly Tunisia files."""
    import xarray as xr

    from ..utils import standardise

    s = cfg.section("era5land_hourly")
    root = cfg.path(s["out_dir"])
    tmax_sum, tmin_sum, count = {}, {}, {}
    template = None
    for y in years:
        for m in range(1, 13):
            f = root / str(y) / f"era5land_tunisia_{y}_{m:02d}.nc"
            if not f.exists():
                continue
            with xr.open_dataset(f) as d:
                d = standardise(d)
                if "t2m" not in d:
                    continue
                t = d["t2m"].load() - 273.15
            # local days (UTC+1) are close enough to UTC days for monthly means
            daily = t.resample(time="1D")
            tmax_sum[m] = tmax_sum.get(m, 0) + daily.max().mean("time").values
            tmin_sum[m] = tmin_sum.get(m, 0) + daily.min().mean("time").values
            count[m] = count.get(m, 0) + 1
            template = t.isel(time=0, drop=True)
    if len(count) < 12:
        raise SystemExit(f"Hourly t2m files missing for some months in {root} (found months {sorted(count)}). "
                         "Use bioclimatic.method: monthly_means or download them first.")
    tmax = np.stack([tmax_sum[m] / count[m] for m in range(1, 13)])
    tmin = np.stack([tmin_sum[m] / count[m] for m in range(1, 13)])
    return tmax, tmin, template


def compute_q(cfg):
    """Return Q as an xarray DataArray (lat/lon, EPSG:4326)."""
    import xarray as xr

    from ..download.era5land_monthly import open_monthly

    ds = open_monthly(cfg)
    clim = ds.groupby("time.month").mean("time")           # 12 calendar months
    p_annual = clim["tp_mm"].sum("month")                   # mean annual precipitation
    if cfg.section("bioclimatic").get("method", "monthly_means") == "hourly":
        ms = cfg.section("era5land_monthly")
        years = range(int(ms["start_year"]), int(ms["end_year"]) + 1)
        tmax, tmin, template = hourly_extremes(cfg, years)
        tmax_da = xr.DataArray(tmax, dims=("month",) + template.dims,
                               coords={"month": range(1, 13), **template.coords}).interp_like(p_annual, method="nearest")
        tmin_da = xr.DataArray(tmin, dims=("month",) + template.dims,
                               coords={"month": range(1, 13), **template.coords}).interp_like(p_annual, method="nearest")
        m_max, m_min = tmax_da.max("month"), tmin_da.min("month")
        log.info("M and m from hourly daily max/min (Emberger definition)")
    else:
        m_max, m_min = clim["t2m"].max("month"), clim["t2m"].min("month")
        log.info("M and m from monthly mean temperatures (approximation, Q overestimated)")
    q = xr.apply_ufunc(emberger_q, p_annual, m_max, m_min)
    return q.rename("emberger_Q")


def raster_to_vector(classified, transform, clip_geom):
    import geopandas as gpd
    from rasterio.features import shapes
    from shapely.geometry import shape

    records = []
    for geom_dict, value in shapes(classified, transform=transform):
        if value == 0:
            continue
        geom = shape(geom_dict)
        records.append({"geometry": geom if geom.is_valid else geom.buffer(0), "code": int(value)})
    gdf = gpd.GeoDataFrame(records, crs="EPSG:4326")
    gdf["zone_name"] = gdf["code"].map(lambda c: CODE_TO_ZONE[c]["name"])
    gdf = gdf.dissolve(by="zone_name", as_index=False)
    gdf = gpd.clip(gdf, gpd.GeoDataFrame(geometry=[clip_geom], crs="EPSG:4326"))
    gdf["color"] = gdf["zone_name"].map(NAME_TO_COLOR)
    return gdf


def plot_map(gdf, boundary, out_png, title_years):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.patches as mpatches
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": "serif", "axes.linewidth": 0.8})
    fig, ax = plt.subplots(figsize=(8, 10), dpi=150)
    for name in ZONE_ORDER:
        sub = gdf[gdf["zone_name"] == name]
        if not sub.empty:
            sub.plot(ax=ax, color=NAME_TO_COLOR[name], edgecolor="none", alpha=0.9)
    boundary.boundary.plot(ax=ax, color="black", linewidth=1.0, zorder=5)
    patches = [mpatches.Patch(facecolor=NAME_TO_COLOR[z], edgecolor="grey", linewidth=0.5, label=z)
               for z in ZONE_ORDER if z in gdf["zone_name"].values]
    ax.legend(handles=patches, title="Bioclimatic zone\n(Emberger index Q)", loc="lower left")
    ax.set_xlabel("Longitude (°E)")
    ax.set_ylabel("Latitude (°N)")
    ax.set_title(f"Bioclimatic map of Tunisia\nEmberger classification (ERA5-Land, {title_years})",
                 fontsize=12, fontweight="bold")
    fig.savefig(out_png, dpi=200, bbox_inches="tight")
    plt.close(fig)


def run(cfg) -> None:
    import rioxarray  # noqa: F401  (registers .rio)
    from shapely.geometry import mapping

    from ..download.era5land_monthly import download
    from ..utils import write_tif

    s = cfg.section("bioclimatic")
    ms = cfg.section("era5land_monthly")
    out_dir = cfg.path(s["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    log.info("STEP 1: Tunisia borders (GADM)")
    tn = tunisia_boundary(out_dir)
    tn_union = tn.geometry.union_all() if hasattr(tn.geometry, "union_all") else tn.geometry.unary_union

    log.info("STEP 2: ERA5-Land monthly means")
    download(cfg)

    log.info("STEP 3: Emberger Q")
    q = compute_q(cfg).rio.write_crs("EPSG:4326").rio.set_spatial_dims(x_dim="longitude", y_dim="latitude")
    q = q.rio.clip([mapping(tn_union)], crs="EPSG:4326", drop=True)
    q_vals, transform = q.values.astype("float32"), q.rio.transform()
    write_tif(out_dir / "emberger_Q.tif", q_vals, transform, "EPSG:4326", -9999.0)

    log.info("STEP 4: Classify zones")
    classified = classify_zones(q_vals)
    write_tif(out_dir / "bioclimatic_zones.tif", classified, transform, "EPSG:4326", 0, dtype="uint8")

    log.info("STEP 5: Vectorise")
    gdf = raster_to_vector(classified, transform, tn_union)
    shp = out_dir / "bioclimatic_zones_era5.shp"
    gdf[["zone_name", "code", "geometry"]].to_file(shp)

    log.info("STEP 6: Map")
    png = out_dir / "tunisia_bioclimatic_map_era5.png"
    plot_map(gdf, tn, png, f"{ms['start_year']}-{ms['end_year']}")
    log.info(f"Done.\n  {shp}\n  {png}")

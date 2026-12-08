"""SoilGrids texture (clay/sand/silt) + ISRIC Global Soil Salinity Map, clipped to the region.

Origin: Soil_data_download.ipynb

Outputs in <soil.out_dir>/:
    clay_0-5cm_mean.tif, sand_0-5cm_mean.tif, silt_0-5cm_mean.tif   (SoilGrids, 250 m, g/kg)
    salinity_<year>_sidi_bouzid.tif                                  (ISRIC salinity map)
"""

from __future__ import annotations

import re

from ..utils import log, region_geometry


def _bbox(cfg):
    (w, s, e, n), _ = region_geometry(cfg)
    return dict(west=w, south=s, east=e, north=n)


def download_soilgrids_layer(prop: str, coverage_id: str, out_path, bbox: dict) -> None:
    import pyproj
    from owslib.wcs import WebCoverageService

    wcs = WebCoverageService(f"https://maps.isric.org/mapserv?map=/map/{prop}.map", version="2.0.1")
    if coverage_id not in wcs.contents:
        raise ValueError(f"Coverage '{coverage_id}' not found. Some available: {list(wcs.contents)[:10]}")

    igh = pyproj.CRS.from_proj4("+proj=igh +lat_0=0 +lon_0=0 +datum=WGS84 +units=m +no_defs")
    to_igh = pyproj.Transformer.from_crs("EPSG:4326", igh, always_xy=True)
    x0, y0 = to_igh.transform(bbox["west"], bbox["south"])
    x1, y1 = to_igh.transform(bbox["east"], bbox["north"])
    log.info(f"  Fetching {coverage_id} via WCS...")
    resp = wcs.getCoverage(
        identifier=coverage_id,  # a string, not a list
        crs="http://www.opengis.net/def/crs/EPSG/0/152160",
        subsets=[("X", min(x0, x1), max(x0, x1)), ("Y", min(y0, y1), max(y0, y1))],
        resx=250, resy=250, format="GEOTIFF_INT16",
    )
    with open(out_path, "wb") as f:
        f.write(resp.read())
    log.info(f"  saved {out_path}")


def download_salinity(cfg, bbox: dict) -> None:
    import rasterio
    import requests
    from rasterio.merge import merge
    from rasterio.warp import transform_bounds
    from rasterio.windows import from_bounds
    from rasterio.windows import transform as window_transform

    s = cfg.section("soil")
    out_dir = cfg.path(s["out_dir"])
    year = int(s.get("salinity_year", 2016))
    base = f"https://files.isric.org/public/global_soil_salinity/salmap{year}/"
    log.info(f"Fetching soil salinity map {year} ...")
    resp = requests.get(base, timeout=30)
    resp.raise_for_status()
    tiles = [t for t in re.findall(r'href="([^"]+\.tif)"', resp.text) if not t.startswith("http")]
    if not tiles:
        raise RuntimeError(f"No .tif tiles found at {base}")

    tmp_dir = out_dir / "_salinity_tiles_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    keep = []
    for tile in tiles:
        url, local = base + tile, tmp_dir / tile
        try:
            with rasterio.open(url) as src:  # reads only the header over HTTP
                tb = src.bounds
                w, so, e, n = transform_bounds("EPSG:4326", src.crs, bbox["west"], bbox["south"],
                                               bbox["east"], bbox["north"])
                if e < tb.left or w > tb.right or n < tb.bottom or so > tb.top:
                    continue
            log.info(f"  tile {tile} overlaps the region, downloading")
            if not local.exists():
                r = requests.get(url, timeout=300)
                r.raise_for_status()
                local.write_bytes(r.content)
            keep.append(local)
        except Exception as err:
            log.info(f"  Warning: could not inspect tile {tile}: {err}")
    if not keep:
        raise RuntimeError("No salinity tile overlaps the region bounding box.")

    srcs = [rasterio.open(p) for p in keep]
    try:
        mosaic, mtransform = merge(srcs)
        crs = srcs[0].crs
        left, bottom, right, top = transform_bounds("EPSG:4326", crs, bbox["west"], bbox["south"],
                                                    bbox["east"], bbox["north"])
        win = from_bounds(left, bottom, right, top, transform=mtransform).round_offsets().round_lengths()
        r0, c0 = int(win.row_off), int(win.col_off)
        clipped = mosaic[:, r0:r0 + int(win.height), c0:c0 + int(win.width)]
        profile = srcs[0].profile.copy()
        profile.update(height=clipped.shape[1], width=clipped.shape[2],
                       transform=window_transform(win, mtransform), crs=crs)
    finally:
        for src in srcs:
            src.close()
    out = out_dir / f"salinity_{year}_sidi_bouzid.tif"
    with rasterio.open(out, "w", **profile) as dst:
        dst.write(clipped)
    log.info(f"  saved {out}")


def run(cfg) -> None:
    s = cfg.section("soil")
    out_dir = cfg.path(s["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    bbox = _bbox(cfg)
    depth = s.get("soilgrids_depth", "0-5cm")
    log.info("SoilGrids texture layers ...")
    for prop in s.get("soilgrids_properties", ["clay", "sand", "silt"]):
        cov = f"{prop}_{depth}_mean"
        download_soilgrids_layer(prop, cov, out_dir / f"{cov}.tif", bbox)
    download_salinity(cfg, bbox)
    log.info(f"Done. Soil layers in {out_dir}")

"""MODIS MOD13Q1 (250 m, 16-day) NDVI: tile check, cloud masking, gap filling, mosaic.

Origins: hdf_check.ipynb (Windows version), hdf_ndvi_server.ipynb (server version),
         HDFtoNetcdf.ipynb

Steps (each is a separate pipeline step):
  modis-check   report of missing tiles per date               -> <clean_dir>/../tile_report.csv
  modis-clean   QA mask + reproject each HDF to EPSG:4326 GeoTIFF -> <clean_dir>/
  modis-fill    per tile, fill gaps in time + Savitzky-Golay     -> <filled_dir>/
  modis-mosaic  merge tiles per date and clip to Tunisia bbox    -> <mosaic_dir>/NDVI_Tunisia_<date>.tif
  modis-netcdf  optional: one HDF subdataset -> NetCDF           -> <netcdf_dir>/

Requires GDAL with the HDF4 driver (conda install -c conda-forge gdal libgdal-hdf4).

FIXES vs. the notebooks:
  * QA mask: "(A<=1)*B" also kept pixel reliability -1 (= fill / no data), so the
    NDVI fill value -3000 leaked into the "clean" files. Now only reliability
    values listed in keep_reliability (default 0 good, 1 marginal) are kept.
  * Masking and reprojection use the GDAL Python API with an in-memory
    intermediate instead of a shared TEMP_CLEAN.tif + subprocess (the cause of
    the Windows gdalwarp crash on MOD13Q1.A2001257). Failures are logged and
    the run continues.
  * Gap filling is vectorised: the same linear interpolation + Savitzky-Golay
    filter, on whole chunks at once instead of pixel by pixel
    (np.apply_along_axis) -> minutes instead of ~50 hours per tile.
  * The output nodata is written directly, so the separate "fix nodata" pass
    is no longer needed (still available as set_nodata() for old files).
  * HDFtoNetcdf used the 500 m product's subdataset name
    (MOD_Grid_16DAY_500m:NDVI); for MOD13Q1 it is now the 250 m name.
"""

from __future__ import annotations

import re
from collections import defaultdict
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from ..utils import log

NDVI_SUB = "MODIS_Grid_16DAY_250m_500m_VI:250m 16 days NDVI"
QA_SUB = "MODIS_Grid_16DAY_250m_500m_VI:250m 16 days pixel reliability"
NAME_RE = re.compile(r"MOD13Q1\.A(\d{7})\.(h\d{2}v\d{2})\.", re.IGNORECASE)


def parse_name(name: str):
    """'MOD13Q1.A2000049.h18v05....hdf' -> ('A2000049', 'h18v05', datetime)."""
    m = NAME_RE.search(name)
    if not m:
        return None
    yyyyddd, tile = m.group(1), m.group(2).lower()
    date = datetime(int(yyyyddd[:4]), 1, 1) + timedelta(days=int(yyyyddd[4:]) - 1)
    return f"A{yyyyddd}", tile, date


# ------------------------------------------------------------------ check
def check_tiles(cfg) -> None:
    import pandas as pd

    s = cfg.section("modis_ndvi")
    hdf_dir = cfg.path(s["hdf_dir"])
    tiles_per_date, all_tiles = defaultdict(set), set()
    for f in hdf_dir.glob("*.hdf"):
        p = parse_name(f.name)
        if p is None:
            log.info(f"Unexpected file name: {f.name}")
            continue
        date_code, tile, _ = p
        tiles_per_date[date_code].add(tile)
        all_tiles.add(tile)
    if not tiles_per_date:
        raise SystemExit(f"No MOD13Q1 .hdf files in {hdf_dir}")

    expected = set(s.get("tiles") or all_tiles)
    rows = []
    for date_code in sorted(tiles_per_date):
        present = tiles_per_date[date_code]
        missing = sorted(expected - present)
        rows.append(dict(date=date_code, n_present=len(present & expected), n_missing=len(missing),
                         missing_tiles=" ".join(missing)))
    df = pd.DataFrame(rows)
    out = cfg.path(s["clean_dir"]).parent / "tile_report.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    complete = int((df.n_missing == 0).sum())
    log.info(f"Tiles found: {sorted(all_tiles)}; expected: {sorted(expected)}")
    log.info(f"{len(df)} dates, {complete} complete, {len(df) - complete} with missing tiles. Report: {out}")
    for r in rows:
        if r["n_missing"]:
            log.info(f"  {r['date']}: missing {r['missing_tiles']}")


# ------------------------------------------------------------------ clean
def clean_one(hdf: Path, out_tif: Path, keep_reliability, nodata: int = -9999) -> None:
    from osgeo import gdal

    gdal.UseExceptions()
    qa_ds = gdal.Open(f'HDF4_EOS:EOS_GRID:"{hdf}":{QA_SUB}')
    nd_ds = gdal.Open(f'HDF4_EOS:EOS_GRID:"{hdf}":{NDVI_SUB}')
    qa = qa_ds.ReadAsArray()
    ndvi = nd_ds.ReadAsArray()
    good = np.isin(qa, keep_reliability)
    out = np.where(good, ndvi, nodata).astype("int16")

    mem = gdal.GetDriverByName("MEM").Create("", nd_ds.RasterXSize, nd_ds.RasterYSize, 1, gdal.GDT_Int16)
    mem.SetGeoTransform(nd_ds.GetGeoTransform())
    mem.SetProjection(nd_ds.GetProjection())
    band = mem.GetRasterBand(1)
    band.WriteArray(out)
    band.SetNoDataValue(nodata)
    gdal.Warp(str(out_tif), mem, dstSRS="EPSG:4326", resampleAlg="near", srcNodata=nodata,
              dstNodata=nodata, creationOptions=["COMPRESS=LZW", "TILED=YES"])
    qa_ds = nd_ds = mem = None


def clean(cfg) -> None:
    s = cfg.section("modis_ndvi")
    hdf_dir, out_dir = cfg.path(s["hdf_dir"]), cfg.path(s["clean_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    keep = [int(v) for v in s.get("keep_reliability", [0, 1])]
    failed_log = out_dir / "failed_files.txt"
    failed = []
    files = sorted(hdf_dir.glob("*.hdf"))
    log.info(f"{len(files)} HDF files; keeping pixel reliability {keep}")
    for i, hdf in enumerate(files, 1):
        out_tif = out_dir / (hdf.stem + ".tif")
        if out_tif.exists():
            continue
        try:
            clean_one(hdf, out_tif, keep)
            if i % 50 == 0 or i == len(files):
                log.info(f"  {i}/{len(files)}")
        except Exception as e:
            log.info(f"  FAILED {hdf.name}: {e}")
            out_tif.unlink(missing_ok=True)
            failed.append(hdf.name)
    failed_log.write_text("\n".join(failed))
    log.info(f"Done. {len(failed)} failures (listed in {failed_log}).")


def set_nodata(folder: Path, nodata: float = -9999) -> None:
    """Rewrite the nodata tag of every GeoTIFF in a folder (for files made by the old notebooks)."""
    import rasterio

    for tif in Path(folder).glob("*.tif"):
        with rasterio.open(tif, "r+") as ds:
            ds.nodata = nodata
        log.info(f"nodata set in {tif.name}")


# ------------------------------------------------------------------- fill
def fill_and_smooth(stack: np.ndarray, window: int = 7, polyorder: int = 2) -> np.ndarray:
    """Vectorised gap filling along axis 0 (time).

    For every pixel: NaNs are filled by linear interpolation in time (constant
    extrapolation at the ends, like np.interp), then the series is smoothed
    with a Savitzky-Golay filter. Pixels that are NaN at every date stay NaN.
    Equivalent to the notebook's fast_interpolate_smooth applied pixel by pixel.
    """
    from scipy.signal import savgol_filter

    y = np.asarray(stack, dtype="float64")
    t = y.shape[0]
    flat = y.reshape(t, -1)
    valid = ~np.isnan(flat)
    idx = np.broadcast_to(np.arange(t)[:, None], flat.shape)

    prev_i = np.maximum.accumulate(np.where(valid, idx, -1), axis=0)
    next_i = np.minimum.accumulate(np.where(valid, idx, t)[::-1], axis=0)[::-1]
    pc, nc = np.clip(prev_i, 0, t - 1), np.clip(next_i, 0, t - 1)
    v_prev = np.take_along_axis(flat, pc, axis=0)
    v_next = np.take_along_axis(flat, nc, axis=0)

    span = (next_i - prev_i).astype("float64")
    w = np.divide(idx - prev_i, span, out=np.zeros_like(span), where=span > 0)
    filled = v_prev + w * (v_next - v_prev)
    filled = np.where(prev_i < 0, v_next, filled)   # before first valid value
    filled = np.where(next_i >= t, v_prev, filled)  # after last valid value
    filled = np.where(valid, flat, filled)

    if t >= window:
        all_nan = ~valid.any(axis=0)
        filled[:, all_nan] = 0.0
        filled = savgol_filter(filled, window_length=window, polyorder=polyorder, axis=0)
        filled[:, all_nan] = np.nan
    else:
        log.info(f"  only {t} dates (< savgol window {window}): gaps filled, no smoothing")
    return filled.reshape(y.shape)


def fill(cfg) -> None:
    import rasterio
    from rasterio.windows import Window

    s = cfg.section("modis_ndvi")
    in_dir, out_dir = cfg.path(s["clean_dir"]), cfg.path(s["filled_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    nodata = -9999
    chunk_rows = int(s.get("chunk_rows", 150))
    for tile in s["tiles"]:
        files = sorted((f for f in in_dir.glob("*.tif") if tile in f.name),
                       key=lambda f: parse_name(f.name)[2] if parse_name(f.name) else f.name)
        if not files:
            log.info(f"[{tile}] no files, skipped")
            continue
        if (out_dir / files[-1].name).exists():
            log.info(f"[{tile}] already processed, skipped")
            continue
        log.info(f"[{tile}] {len(files)} dates")
        with ExitStack() as stack:
            srcs = [stack.enter_context(rasterio.open(f)) for f in files]
            meta = srcs[0].meta.copy()
            meta.update(nodata=nodata, compress="lzw")
            h, w = srcs[0].height, srcs[0].width
            dsts = [stack.enter_context(rasterio.open(out_dir / f.name, "w", **meta)) for f in files]
            for r in range(0, h, chunk_rows):
                win = Window(0, r, w, min(chunk_rows, h - r))
                chunk = np.array([src.read(1, window=win) for src in srcs], dtype="float32")
                chunk[chunk == nodata] = np.nan
                out = fill_and_smooth(chunk, int(s.get("savgol_window", 7)), int(s.get("savgol_polyorder", 2)))
                out = np.nan_to_num(out, nan=nodata)
                for i, dst in enumerate(dsts):
                    dst.write(out[i].astype(meta["dtype"]), 1, window=win)
                log.info(f"[{tile}] {min(r + chunk_rows, h) / h * 100:.0f}%")
    log.info("All tiles filled.")


# ----------------------------------------------------------------- mosaic
def mosaic(cfg) -> None:
    import rasterio
    from rasterio.mask import mask
    from rasterio.merge import merge
    from shapely.geometry import box

    s = cfg.section("modis_ndvi")
    in_dir, out_dir = cfg.path(s["filled_dir"]), cfg.path(s["mosaic_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    nodata = -9999
    geo = [box(*s["bbox_wgs84"]).__geo_interface__]
    essential = s.get("essential_tiles", [])

    by_date = defaultdict(list)
    for f in in_dir.glob("*.tif"):
        p = parse_name(f.name)
        if p:
            by_date[p[0]].append((p[1], f))
    log.info(f"{len(by_date)} dates to mosaic")
    done, skipped = 0, []
    for date_code in sorted(by_date):
        out_path = out_dir / f"NDVI_Tunisia_{date_code}.tif"
        if out_path.exists():
            continue
        tiles = {t for t, _ in by_date[date_code]}
        missing = [t for t in essential if t not in tiles]
        if missing:
            log.info(f"[{date_code}] skipped: missing essential tiles {missing}")
            skipped.append(date_code)
            continue
        try:
            with ExitStack() as stack:
                srcs = [stack.enter_context(rasterio.open(f)) for _, f in by_date[date_code]]
                arr, trans = merge(srcs, nodata=nodata)
                meta = srcs[0].meta.copy()
                meta.update(height=arr.shape[1], width=arr.shape[2], transform=trans, nodata=nodata, compress="lzw")
            with rasterio.io.MemoryFile() as mem:
                with mem.open(**meta) as tmp:
                    tmp.write(arr)
                    clipped, ctrans = mask(tmp, geo, crop=True, nodata=nodata)
            meta.update(height=clipped.shape[1], width=clipped.shape[2], transform=ctrans)
            with rasterio.open(out_path, "w", **meta) as dst:
                dst.write(clipped)
            done += 1
            if done % 10 == 0:
                log.info(f"  {done} dates written")
        except Exception as e:
            log.info(f"[{date_code}] error: {e}")
    log.info(f"Mosaic done: {done} written, {len(skipped)} skipped (incomplete). Output: {out_dir}")


# ---------------------------------------------------------------- netcdf
def to_netcdf(cfg, subdataset: str = NDVI_SUB) -> None:
    from osgeo import gdal

    gdal.UseExceptions()
    s = cfg.section("modis_ndvi")
    hdf_dir, out_dir = cfg.path(s["hdf_dir"]), cfg.path(s["netcdf_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = subdataset.split(":")[-1].replace(" ", "_")
    files = sorted(hdf_dir.glob("*.hdf"))
    for hdf in files:
        out = out_dir / f"{hdf.stem}_{tag}.nc"
        if not out.exists():
            gdal.Translate(str(out), f'HDF4_EOS:EOS_GRID:"{hdf}":{subdataset}', format="NetCDF")
    log.info(f"{len(files)} files converted to NetCDF in {out_dir}")

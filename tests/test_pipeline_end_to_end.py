"""Runs the real pipeline steps on synthetic data: extract -> UTM -> moisture -> monthly -> align -> SDM."""

from __future__ import annotations

import numpy as np
import pytest
import rasterio

from climpipe.cli import main
from climpipe.config import Config


def run(cfg_path, step, *extra):
    assert main([step, "--config", str(cfg_path), *extra]) == 0, f"step {step} failed"


def test_extract_region(synthetic_project):
    run(synthetic_project, "extract-region")
    cfg = Config.load(synthetic_project)
    tif_root = cfg.path("processed/sidi_bouzid/tif")
    for v in ("t2m", "stl2", "stl3"):
        files = sorted((tif_root / v / "1990").glob("*.tif"))
        assert len(files) == 48
    with rasterio.open(tif_root / "t2m/1990/t2m_19900101_12.tif") as r:
        a = r.read(1)
        assert str(r.crs) == "EPSG:4326"
        assert abs(r.res[0] - 0.1) < 1e-9
        assert 0 < np.nanmean(a) < 40          # Kelvin converted to °C
    # second run skips
    run(synthetic_project, "extract-region")


def test_reproject_utm(synthetic_project):
    run(synthetic_project, "reproject-utm")
    cfg = Config.load(synthetic_project)
    src = cfg.path("processed/sidi_bouzid/tif/t2m/1990/t2m_19900101_12.tif")
    dst = cfg.path("processed/sidi_bouzid/tif/t2m_32632/1990/t2m_19900101_12.tif")
    with rasterio.open(src) as s, rasterio.open(dst) as d:
        a, b = s.read(1), d.read(1, masked=True)
        assert str(d.crs) == "EPSG:32632" and d.res == (1000.0, 1000.0)
        # nearest neighbour: every output value is one of the source values
        assert np.isin(np.round(b.compressed(), 4), np.round(a.ravel(), 4)).all()


def test_moisture_tifs(synthetic_project):
    run(synthetic_project, "moisture-tifs")
    cfg = Config.load(synthetic_project)
    out = cfg.path("processed/sidi_bouzid/tif")
    with rasterio.open(out / "t2m_32632/1990/t2m_19900101_12.tif") as t, \
         rasterio.open(out / "rh_32632/1990/rh_19900101_12.tif") as rh, \
         rasterio.open(out / "tp_32632/1990/tp_19900101_00.tif") as tp:
        assert t.transform == rh.transform and t.shape == rh.shape     # same grid as t2m
        rhv = rh.read(1, masked=True)
        assert 0 <= rhv.min() and rhv.max() <= 100
        # 0.1 mm/h synthetic rain; first hour uses Dec 31 23 UTC from the zip-folder month
        assert np.allclose(tp.read(1, masked=True).compressed(), 0.1, atol=1e-4)


def test_monthly_tifs_and_align(synthetic_project):
    from climpipe.download.era5land_monthly import write_monthly_tifs

    cfg = Config.load(synthetic_project)
    write_monthly_tifs(cfg)
    assert len(list(cfg.path("processed/monthly_tifs").glob("ERA5Land_temp_*.tif"))) == 24
    run(synthetic_project, "align-layers")
    layers = sorted(cfg.path("layers/aligned").glob("*.tif"))
    assert len(layers) == 9
    grids = set()
    for f in layers:
        with rasterio.open(f) as r:
            grids.add((r.shape, tuple(r.transform)[:6], str(r.crs)))
    assert len(grids) == 1
    with rasterio.open(cfg.path("layers/aligned/landcover.tif")) as r:
        vals = set(np.unique(r.read(1, masked=True).compressed()).astype(int))
        assert vals <= {10, 20, 30, 40, 60}      # mode resampling keeps class codes


def test_sdm(synthetic_project):
    pytest.importorskip("elapid")
    run(synthetic_project, "sdm")
    cfg = Config.load(synthetic_project)
    out = cfg.path("outputs/sdm")
    assert (out / "sdm_summary.csv").exists()
    for sp in ("Psammomys_obesus", "Meriones_shawi"):
        with rasterio.open(out / f"{sp}_suitability.tif") as r:
            v = r.read(1, masked=True)
            assert 0 <= v.min() and v.max() <= 1
        assert (out / f"{sp}_suitability.qml").exists()
        assert (out / f"{sp}_map_with_legend.png").exists()

"""Wind steps on synthetic ERA5 u10/v10 files."""

import numpy as np
import pandas as pd
import pytest
import rasterio

from climpipe.cli import main
from climpipe.config import Config
from climpipe.process.wind import wind_direction, wind_speed


def run(cfg_path, step, *extra):
    assert main([step, "--config", str(cfg_path), *extra]) == 0, step


@pytest.mark.parametrize("u,v,expected", [(0, -5, 0), (-5, 0, 90), (0, 5, 180), (5, 0, 270), (3, -4, 323.13)])
def test_direction_is_where_wind_comes_from(u, v, expected):
    assert wind_direction(np.array(u, float), np.array(v, float)) == pytest.approx(expected, abs=0.01)
    assert wind_speed(3.0, 4.0) == 5.0


def test_wind_check_and_speed_dir(synthetic_project):
    run(synthetic_project, "wind-check", "--set", "wind.merge_all_years=true")
    cfg = Config.load(synthetic_project)
    out = cfg.path("processed/wind")
    rep = pd.read_csv(out / "wind_file_report.csv")
    assert len(rep) == 2 and rep.hourly.all() and (rep.u10_missing == 0).all()
    assert (out / "era5_wind_allyears.nc").exists()

    run(synthetic_project, "wind-speed-dir")
    import xarray as xr

    with xr.open_dataset(out / "speed_dir_nc/speed_dir_ERA5_Tunisia_wind_1990.nc") as ds:
        assert np.allclose(ds.wind_speed.sel(longitude=8.0), 5.0)
        assert np.allclose(ds.wind_dir.sel(longitude=11.0), 0.0)        # u=0, v<0: from the north


def test_wind_tifs_on_t2m_grid(synthetic_project):
    cfg = Config.load(synthetic_project)
    if not list(cfg.path("processed/sidi_bouzid/tif/t2m_32632").glob("*/*.tif")):
        run(synthetic_project, "extract-region")
        run(synthetic_project, "reproject-utm")
    run(synthetic_project, "wind-tifs")
    tif = cfg.path("processed/wind/tif")
    assert len(list((tif / "wind_speed/1990").glob("wind_speed_19901231_*.tif"))) == 24
    t2m = next(cfg.path("processed/sidi_bouzid/tif/t2m_32632/1990").glob("*.tif"))
    with rasterio.open(tif / "wind_dir_32632/1991/wind_dir_19910101_05.tif") as w, rasterio.open(t2m) as t:
        assert w.crs == t.crs and w.transform == t.transform and w.shape == t.shape
        vals = np.unique(w.read(1, masked=True).compressed().astype("float64"))
        assert all(np.isclose(v, 0.0, atol=0.01) or np.isclose(v, 323.13, atol=0.01) for v in vals), vals
        # nearest neighbour: only the two source directions, no averaged angles


def test_wind_tifs_own_grid_index_names(synthetic_project, tmp_path):
    # reuse speed_dir NetCDF from the previous test in a separate output folder
    cfg = Config.load(synthetic_project)
    import shutil

    shutil.copytree(cfg.path("processed/wind/speed_dir_nc"), tmp_path / "speed_dir_nc")
    run(synthetic_project, "wind-tifs", "--set", f"wind.out_dir={tmp_path}", "--set", "wind.utm_grid=own",
        "--set", "wind.name_style=index")
    f = tmp_path / "tif/wind_speed_32632/1990/speed_dir_ERA5_Tunisia_wind_1990_speed_hour_0001.tif"
    with rasterio.open(f) as r:
        assert str(r.crs) == "EPSG:32632" and r.res == (5000.0, 5000.0)


def test_wind_csv(synthetic_project):
    run(synthetic_project, "wind-csv")
    cfg = Config.load(synthetic_project)
    hourly = pd.read_csv(cfg.path("processed/wind/era5_wind_hourly.csv"))
    assert list(hourly.columns) == ["time", "u10", "v10"] and len(hourly) == 48
    daily = pd.read_csv(cfg.path("processed/wind/era5_wind_daily.csv"))
    assert {"speed", "speed_mean", "dir"} <= set(daily.columns)
    assert (daily.speed_mean >= daily.speed - 1e-6).all()

"""Unit tests for the scientific helpers (no downloads)."""

from __future__ import annotations

import datetime as dt
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
import pytest

from climpipe.config import Config
from climpipe.download.era5land_hourly import is_valid, months_to_download
from climpipe.process.bioclimatic import classify_zones, emberger_q
from climpipe.process.modis_ndvi import fill_and_smooth, parse_name
from climpipe.process.moisture_tifs import deaccumulate_tp, relative_humidity
from climpipe.sdm.qgis_style import suitability_qml


# ----------------------------------------------------------------- config
def test_config_overrides(tmp_path):
    cfg = Config.load(Config.load().source.parent / "config.example.yaml")
    cfg.apply_overrides(["era5land_hourly.start_year=2000", "reproject_utm.variables=[t2m]"])
    assert cfg["era5land_hourly"]["start_year"] == 2000
    assert cfg["reproject_utm"]["variables"] == ["t2m"]
    out = cfg.save(tmp_path / "c.yaml")
    assert Config.load(out)["era5land_hourly"]["start_year"] == 2000
    assert cfg.path("raw/x").is_absolute()


# ------------------------------------------------------------- downloads
def test_months_to_download_stops_at_last_available():
    months = list(months_to_download(2024, 2026, today=dt.date(2025, 3, 20)))
    assert months[0] == (2024, 1) and months[-1] == (2025, 3)
    months = list(months_to_download(2024, 2026, today=dt.date(2025, 3, 5)))
    assert months[-1] == (2025, 2)


def test_is_valid_checks_requested_variables_only(tmp_path):
    """Notebook bug: stl2-only files were judged invalid because t2m/stl3 were required."""
    import xarray as xr

    f = tmp_path / "m.nc"
    xr.Dataset({"stl2": (("x",), np.zeros(3))}).to_netcdf(f)
    assert is_valid(f, ["stl2"])
    assert not is_valid(f, ["t2m", "stl2", "stl3"])
    assert not is_valid(tmp_path / "missing.nc", ["stl2"])


# -------------------------------------------------------------- moisture
def test_relative_humidity():
    assert relative_humidity(np.array(20.0), np.array(20.0)) == pytest.approx(100)
    assert relative_humidity(np.array(30.0), np.array(10.0)) == pytest.approx(28.5, abs=0.5)


def test_deaccumulate_tp():
    times = pd.date_range("2000-01-01 00:00", periods=26, freq="h")
    acc = np.where(times.hour == 0, 24, times.hour) * 1e-4      # 0.1 mm every hour
    rain = deaccumulate_tp(acc[:, None], times, pd.Timestamp("1999-12-31 23:00"), np.array([23e-4]))
    assert np.allclose(rain, 0.1)
    rain = deaccumulate_tp(acc[:, None], times)                  # no previous month -> first hour NaN
    assert np.isnan(rain[0]).all() and np.allclose(rain[1:], 0.1)


# ------------------------------------------------------------ bioclimatic
def test_emberger_and_zones():
    q = emberger_q(np.array([600.0, 50.0, 300.0]), np.array([35.0, 40.0, 30.0]), np.array([5.0, 5.0, 29.95]))
    assert q[0] == pytest.approx(3.43 * 600 / 30)
    assert np.isnan(q[2])                                        # M - m < 0.1 -> undefined
    z = classify_zones(np.array([np.nan, 5, 20, 40, 80, 150]))
    assert z.tolist() == [0, 1, 2, 3, 4, 5]


# ------------------------------------------------------------------ MODIS
def test_parse_modis_name():
    date_code, tile, date = parse_name("MOD13Q1.A2001257.h18v05.061.2020064231223.hdf")
    assert (date_code, tile, date.month, date.day) == ("A2001257", "h18v05", 9, 14)


def test_fill_matches_notebook_algorithm():
    """Vectorised fill == the notebook's per-pixel np.interp + savgol_filter."""
    from scipy.signal import savgol_filter

    rng = np.random.default_rng(0)
    stack = rng.normal(5000, 800, (24, 6, 7))
    stack[rng.random(stack.shape) < 0.3] = np.nan
    stack[:, 0, 0] = np.nan                                      # all-NaN pixel stays NaN
    stack[:5, 1, 1] = np.nan                                     # leading gap
    stack[-4:, 2, 2] = np.nan                                    # trailing gap

    def notebook(y):
        y = y.copy()
        nans = np.isnan(y)
        if np.all(nans):
            return y
        i = np.arange(len(y))
        y[nans] = np.interp(i[nans], i[~nans], y[~nans])
        return savgol_filter(y, window_length=7, polyorder=2)

    expected = np.apply_along_axis(notebook, 0, stack)
    got = fill_and_smooth(stack, 7, 2)
    assert np.isnan(got[:, 0, 0]).all()
    assert np.allclose(got, expected, equal_nan=True)


def test_qml_is_valid_xml():
    root = ET.fromstring(suitability_qml().split("\n", 1)[1])
    assert len(root.findall(".//item")) == 6

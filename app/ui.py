"""Shared helpers for the Streamlit pages: config editing, running steps, data status."""

from __future__ import annotations

import datetime as dt
import importlib
import os
import subprocess
import sys
from pathlib import Path

import streamlit as st
import yaml

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from climpipe.cli import STEPS, Step  # noqa: E402
from climpipe.config import DEFAULT_CONFIG, Config  # noqa: E402


# ------------------------------------------------------------------ config
def read_only() -> bool:
    """True on the public demo: set CLIMPIPE_READONLY=1 (env) or readonly = true (Streamlit secrets)."""
    if os.environ.get("CLIMPIPE_READONLY", "").lower() in ("1", "true", "yes"):
        return True
    try:
        return bool(st.secrets.get("readonly", False))
    except Exception:
        return False


def page_setup(title: str, icon: str = "🌍"):
    st.set_page_config(page_title=f"{title} · Climate pipeline", page_icon=icon, layout="wide")
    cfg = get_config()
    if read_only():
        st.info("👀 Public demo (read-only): settings cannot be saved and steps cannot be run here. "
                "Install the pipeline on your own computer to process data.", icon="ℹ️")
    with st.sidebar:
        st.caption("Configuration file")
        st.code(str(cfg.source), language=None)
        st.caption("Data folder")
        st.code(str(cfg.data_root), language=None)
        if st.button("Reload config from disk"):
            st.session_state.pop("cfg", None)
            st.rerun()
    return cfg


def get_config() -> Config:
    if "cfg" not in st.session_state:
        path = os.environ.get("CLIMPIPE_CONFIG") or DEFAULT_CONFIG
        st.session_state.cfg = Config.load(path)
    return st.session_state.cfg


def _widget(section: str, key: str, value, help_text=None):
    wkey = f"w_{section}_{key}"
    label = key.replace("_", " ")
    if isinstance(value, bool):
        return st.checkbox(label, value=value, key=wkey, help=help_text)
    if isinstance(value, int):
        return int(st.number_input(label, value=value, step=1, key=wkey, help=help_text))
    if isinstance(value, float):
        return float(st.number_input(label, value=value, key=wkey, format="%g", help=help_text))
    if isinstance(value, list) and all(not isinstance(v, (dict, list)) for v in value):
        raw = st.text_input(label, value=yaml.safe_dump(value, default_flow_style=True).strip(), key=wkey,
                            help=help_text or "YAML list, e.g. [a, b, c]")
        try:
            parsed = yaml.safe_load(raw)
            return parsed if isinstance(parsed, list) else [parsed]
        except yaml.YAMLError:
            st.error(f"{label}: not a valid list")
            return value
    if isinstance(value, (list, dict)):
        raw = st.text_area(label, value=yaml.safe_dump(value, sort_keys=False), key=wkey, height=180, help=help_text)
        try:
            return yaml.safe_load(raw)
        except yaml.YAMLError:
            st.error(f"{label}: invalid YAML")
            return value
    return st.text_input(label, value="" if value is None else str(value), key=wkey, help=help_text)


def edit_section(cfg: Config, section: str, columns: int = 3) -> dict:
    """Render widgets for one config section; returns the edited copy (not yet saved)."""
    values = cfg.section(section)
    edited = {}
    cols = st.columns(columns)
    simple = [(k, v) for k, v in values.items() if not isinstance(v, (dict,)) and not
              (isinstance(v, list) and any(isinstance(i, (dict, list)) for i in v))]
    complex_ = [(k, v) for k, v in values.items() if (k, v) not in simple]
    for i, (k, v) in enumerate(simple):
        with cols[i % columns]:
            edited[k] = _widget(section, k, v)
    for k, v in complex_:
        edited[k] = _widget(section, k, v)
    return edited


def save_section(cfg: Config, section: str, edited: dict):
    if read_only():
        return
    cfg.data[section] = edited
    cfg.save()


# --------------------------------------------------------------- run steps
def step_doc(step: Step) -> str:
    module = importlib.import_module("climpipe." + step.target.split(":")[0])
    func = getattr(module, step.target.split(":")[1])
    doc = (func.__doc__ if func.__name__ != "run" else None) or module.__doc__ or ""
    return doc.strip()


def run_step(cfg: Config, step: Step, height: int = 320):
    """Run `python -m climpipe <step>` in a subprocess and stream its output."""
    log_dir = cfg.data_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"{dt.datetime.now():%Y%m%d_%H%M%S}_{step.name}.log"
    env = dict(os.environ, PYTHONPATH=str(REPO / "src") + os.pathsep + os.environ.get("PYTHONPATH", ""),
               PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    cmd = [sys.executable, "-m", "climpipe", step.name, "--config", str(cfg.source)]
    box = st.empty()
    lines: list[str] = []
    with st.spinner(f"Running {step.name} … (log: {log_file.name})"):
        proc = subprocess.Popen(cmd, cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", bufsize=1)
        with open(log_file, "w", encoding="utf-8") as lf:
            for i, line in enumerate(proc.stdout):
                lf.write(line)
                lines.append(line.rstrip())
                if i % 5 == 0:
                    box.code("\n".join(lines[-200:]), language=None, height=height)
        code = proc.wait()
    box.code("\n".join(lines[-200:]), language=None, height=height)
    (st.success if code == 0 else st.error)(
        f"{step.name} {'finished' if code == 0 else 'failed'} — full log saved to {log_file}")
    return code


SECTION_TITLES = {
    "wind": "Wind: checks, speed & direction, GeoTIFFs, CSV",
    "modis_ndvi": "MODIS NDVI (MOD13Q1)",
    "gee": "Google Earth Engine exports (DSM, Sentinel-2 NDVI, CHIRPS)",
}


def steps_page(group: str, intro: str):
    """Generic page: one block per config section, with its steps' Run buttons."""
    cfg = page_setup(group)
    st.title(group)
    st.markdown(intro)
    steps = [s for s in STEPS if s.group == group]
    sections: dict[str, list[Step]] = {}
    for s in steps:
        sections.setdefault(s.section, []).append(s)

    for section, sec_steps in sections.items():
        st.divider()
        st.subheader(SECTION_TITLES.get(section, " · ".join(s.title for s in sec_steps)))
        if len(sec_steps) > 1:
            st.markdown("  →  ".join(f"`{s.name}`" for s in sec_steps))
        needs = {s.needs for s in sec_steps if s.needs}
        if needs:
            st.caption("Needs: " + ", ".join(sorted(needs)))
        with st.expander("What this does"):
            for s in sec_steps:
                st.markdown(f"**`{s.name}`**")
                st.text(step_doc(s))
        with st.expander(f"Settings (`{section}`)", expanded=False):
            edited = edit_section(cfg, section)
            if st.button("Save settings", key=f"save_{section}"):
                save_section(cfg, section, edited)
                st.toast(f"Saved {section} to {cfg.source.name}")
        cols = st.columns(len(sec_steps))
        clicked = None
        for col, s in zip(cols, sec_steps):
            if col.button(f"▶ Run {s.name}", key=f"run_{s.name}", width="stretch", type="primary",
                          disabled=read_only()):
                clicked = s
        if clicked:
            save_section(cfg, section, edited)
            run_step(cfg, clicked)


# ------------------------------------------------------------- data status
TRACKED = [
    ("Hourly temperature (Tunisia)", "era5land_hourly", "out_dir"),
    ("Hourly moisture (Tunisia)", "era5land_moisture", "out_dir"),
    ("Hourly wind (Tunisia)", "era5_wind", "out_dir"),
    ("Monthly GeoTIFFs", "era5land_monthly", "tif_dir"),
    ("Soil layers", "soil", "out_dir"),
    ("Wind products", "wind", "out_dir"),
    ("Region hourly GeoTIFFs", "extract_region", "out_dir"),
    ("MODIS NDVI mosaics", "modis_ndvi", "mosaic_dir"),
    ("Bioclimatic map", "bioclimatic", "out_dir"),
    ("Aligned SDM layers", "align", "out_dir"),
    ("SDM results", "sdm", "out_dir"),
]


def data_status(cfg: Config):
    rows = []
    for label, section, key in TRACKED:
        try:
            p = cfg.path(cfg.section(section)[key])
        except KeyError:
            continue
        if p.exists():
            n = sum(1 for _ in os.scandir(p))
            rows.append({"": "✅", "Data": label, "Items (top level)": n, "Folder": str(p)})
        else:
            rows.append({"": "⬜", "Data": label, "Items (top level)": 0, "Folder": str(p)})
    return rows

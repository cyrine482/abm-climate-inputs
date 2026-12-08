"""Browse and check the outputs: rasters, hourly time series, figures, occurrence points."""

import datetime as dt
import os
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
from ui import page_setup

cfg = page_setup("Explore outputs", "🗺️")
st.title("🗺️ Explore outputs")
root = cfg.data_root
tab_raster, tab_ts, tab_fig, tab_occ = st.tabs(["Raster viewer", "Hourly time series", "Figures", "Occurrence points"])

MAX_LIST = 3000


def subdirs(p: Path):
    try:
        return sorted(e.name for e in os.scandir(p) if e.is_dir() and not e.name.startswith("."))
    except FileNotFoundError:
        return []


def files(p: Path, exts, pattern=""):
    out = []
    try:
        for e in os.scandir(p):
            if e.is_file() and e.name.lower().endswith(exts) and pattern.lower() in e.name.lower():
                out.append(e.name)
                if len(out) >= MAX_LIST:
                    break
    except FileNotFoundError:
        pass
    return sorted(out)


# ------------------------------------------------------------ raster viewer
with tab_raster:
    if "browse" not in st.session_state:
        st.session_state.browse = str(root)
    cur = Path(st.session_state.browse)
    st.caption("Folder")
    st.code(str(cur), language=None)
    c1, c2 = st.columns([1, 3])
    if c1.button("⬆ Up", disabled=cur == root or root not in cur.parents):
        st.session_state.browse = str(cur.parent)
        st.rerun()
    dirs = subdirs(cur)
    if dirs:
        pick = c2.selectbox("Open sub-folder", ["—"] + dirs)
        if pick != "—":
            st.session_state.browse = str(cur / pick)
            st.rerun()

    flt = st.text_input("Filter file names (e.g. 19900101)", "")
    tifs = files(cur, (".tif", ".tiff"), flt)
    if not tifs:
        st.info("No GeoTIFF in this folder. Open a sub-folder above.")
    else:
        name = st.selectbox(f"GeoTIFF ({len(tifs)}{'+' if len(tifs) >= MAX_LIST else ''})", tifs)
        import rasterio

        path = cur / name
        with rasterio.open(path) as r:
            a = r.read(1, masked=True).astype("float64")
            info = {"CRS": str(r.crs), "Size (cols x rows)": f"{r.width} x {r.height}",
                    "Pixel size": f"{r.res[0]:g} x {r.res[1]:g}", "nodata": r.nodata,
                    "Bounds": ", ".join(f"{v:.4f}" for v in r.bounds)}
            extent = [r.bounds.left, r.bounds.right, r.bounds.bottom, r.bounds.top]
        left, right = st.columns([3, 2])
        with right:
            st.table(pd.Series(info, name="value").astype(str))
            if a.count():
                stats = {"min": a.min(), "mean": a.mean(), "max": a.max(), "valid pixels": int(a.count()),
                         "valid %": 100 * a.count() / a.size}
                st.table(pd.Series(stats, name="value").map(lambda v: f"{v:.4g}"))
            cmap = st.selectbox("Colour map", ["viridis", "magma", "RdYlBu_r", "YlGnBu", "terrain", "tab10"])
            st.download_button("Download this GeoTIFF", path.read_bytes(), file_name=name)
        with left:
            fig, ax = plt.subplots(figsize=(7, 6))
            im = ax.imshow(a, extent=extent, cmap=cmap, origin="upper")
            fig.colorbar(im, ax=ax, shrink=0.8)
            ax.set_title(name, fontsize=9)
            st.pyplot(fig)
            plt.close(fig)

# --------------------------------------------------------------- time series
with tab_ts:
    st.markdown("Read one pixel through the hourly GeoTIFFs (`<var>_YYYYMMDD_HH.tif`, UTC).")
    roots = {"Temperature & moisture": cfg.path(cfg.section("reproject_utm")["tif_dir"]),
             "Wind": cfg.path(cfg.section("wind")["out_dir"]) / "tif"}
    tif_root = roots[st.radio("Data", list(roots), horizontal=True)]
    variables = subdirs(tif_root)
    if not variables:
        st.info(f"No hourly GeoTIFF folders yet in {tif_root}. Run the Process steps first.")
    else:
        var_dir = st.selectbox("Variable folder", variables,
                               index=variables.index("t2m_32632") if "t2m_32632" in variables else 0)
        c1, c2 = st.columns(2)
        d0 = c1.date_input("From (UTC)", dt.date(1990, 1, 1))
        d1 = c2.date_input("To (UTC)", dt.date(1990, 1, 7))
        c3, c4 = st.columns(2)
        lon = c3.number_input("Longitude (°E)", value=9.48, format="%.4f")
        lat = c4.number_input("Latitude (°N)", value=35.04, format="%.4f")
        if st.button("Plot time series", type="primary"):
            import rasterio
            from pyproj import Transformer

            pat = re.compile(r"_(\d{8})_(\d{2})\.tif$")
            selected = []
            for year in range(d0.year, d1.year + 1):
                for n in files(tif_root / var_dir / str(year), (".tif",)):
                    m = pat.search(n)
                    if m:
                        t = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H")
                        if d0 <= t.date() <= d1:
                            selected.append((t, tif_root / var_dir / str(year) / n))
            if not selected:
                st.warning("No files in that date range.")
            elif len(selected) > 24 * 400:
                st.warning(f"{len(selected)} files: please choose a shorter period (max ~400 days).")
            else:
                vals = []
                with rasterio.open(selected[0][1]) as r0:
                    x, y = Transformer.from_crs("EPSG:4326", r0.crs, always_xy=True).transform(lon, lat)
                    row, col = r0.index(x, y)
                    inside = 0 <= row < r0.height and 0 <= col < r0.width
                if not inside:
                    st.error("That point is outside the raster extent.")
                else:
                    prog = st.progress(0.0)
                    for i, (t, f) in enumerate(selected):
                        with rasterio.open(f) as r:
                            v = r.read(1, window=((row, row + 1), (col, col + 1)))[0, 0]
                            vals.append(np.nan if r.nodata is not None and v == r.nodata else v)
                        if i % 50 == 0:
                            prog.progress(i / len(selected))
                    prog.empty()
                    df = pd.DataFrame({"time (UTC)": [t for t, _ in selected], var_dir: vals}).set_index("time (UTC)")
                    st.line_chart(df)
                    st.download_button("Download CSV", df.to_csv().encode(), f"{var_dir}_{lon}_{lat}.csv")

# ------------------------------------------------------------------ figures
with tab_fig:
    pngs = []
    out_root = root / "outputs"
    if out_root.exists():
        for d, _, fs in os.walk(out_root):
            pngs += [Path(d) / f for f in fs if f.lower().endswith(".png")]
    if not pngs:
        st.info("No figures yet (bioclimatic map and SDM maps appear here).")
    for p in sorted(pngs):
        st.markdown(f"**{p.relative_to(root)}**")
        st.image(str(p), use_container_width=True)
    summary = cfg.path(cfg.section("sdm")["out_dir"]) / "sdm_summary.csv"
    if summary.exists():
        st.subheader("SDM summary")
        st.dataframe(pd.read_csv(summary), hide_index=True)

# --------------------------------------------------------------- occurrences
with tab_occ:
    occ_path = cfg.path(cfg.section("sdm")["occurrences"])
    if not occ_path.exists():
        st.info(f"Occurrence file not found: {occ_path}")
    else:
        occ = pd.read_csv(occ_path)
        species = st.multiselect("Species", sorted(occ["species"].unique()), default=sorted(occ["species"].unique()))
        sub = occ[occ["species"].isin(species)]
        palette = {"Psammomys obesus": "#d62728", "Meriones shawi": "#1f77b4"}
        sub = sub.assign(color=sub["species"].map(palette).fillna("#2ca02c"))
        st.map(sub, latitude="lat", longitude="lon", color="color", size=400)
        st.dataframe(sub.drop(columns="color"), hide_index=True, use_container_width=True)

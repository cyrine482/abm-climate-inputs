"""Climate & environmental data pipeline — graphical interface.

Start with:   streamlit run app/Home.py
"""

import pandas as pd
import streamlit as st
import yaml
from ui import data_status, edit_section, page_setup, read_only, save_section

cfg = page_setup("Home")

st.title("🌍 Climate & environmental data pipeline")
st.markdown(
    "Prepares **ERA5 / ERA5-Land**, **MODIS & Sentinel-2 NDVI**, **elevation** and **soil** data for "
    "vector-borne disease models in Tunisia (Sidi Bouzid case study): hourly GeoTIFFs for **GAMA** "
    "agent-based models, an **Emberger bioclimatic map**, and **MaxEnt species distribution models** for "
    "the leishmaniasis reservoirs *Psammomys obesus* and *Meriones shawi*."
)

st.graphviz_chart(
    """
digraph {
  rankdir=LR; node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10, fillcolor="#eef3f8", color="#8aa4bf"];
  subgraph cluster_d { label="1 · Download"; color="#cccccc"; fontname="Helvetica";
    h [label="ERA5-Land hourly\\nt2m · stl2 · stl3"]; m [label="ERA5-Land hourly\\nd2m · swvl · tp"];
    w [label="ERA5 wind"]; mo [label="ERA5-Land monthly"]; g [label="Earth Engine\\nDSM · NDVI · CHIRPS"];
    s [label="SoilGrids +\\nsalinity"]; md [label="MODIS MOD13Q1\\n(HDF)"]; }
  subgraph cluster_p { label="2 · Process"; color="#cccccc"; fontname="Helvetica";
    e [label="extract-region\\n(EPSG:4326)"]; u [label="reproject-utm\\n(EPSG:32632)"]; mt [label="moisture-tifs\\nrh · swvl · tp"];
    nd [label="modis check → clean\\n→ fill → mosaic"]; b [label="bioclimatic-map\\n(Emberger Q)"]; }
  subgraph cluster_s { label="3 · Layers & SDM"; color="#cccccc"; fontname="Helvetica";
    a [label="align-layers\\n(1 km UTM grid)"]; sdm [label="MaxEnt SDM\\n.tif · .qml · .png"]; }
  gama [label="GAMA models", shape=ellipse, fillcolor="#fdf1dc"];
  h -> e -> u -> gama; m -> mt -> gama; e -> mt; md -> nd; mo -> b; mo -> a; g -> a; s -> a; a -> sdm;
}
"""
)

st.subheader("Data status")
st.dataframe(pd.DataFrame(data_status(cfg)), hide_index=True, width="stretch")

st.subheader("Project & region settings")
c1, c2 = st.columns(2)
with c1:
    st.markdown("**Project**")
    proj = edit_section(cfg, "project", columns=1)
with c2:
    st.markdown("**Region**")
    reg = edit_section(cfg, "region", columns=2)
if st.button("Save project & region settings", type="primary", disabled=read_only()):
    save_section(cfg, "project", proj)
    save_section(cfg, "region", reg)
    st.success(f"Saved to {cfg.source}")

with st.expander("Edit the whole configuration file (YAML)"):
    raw = st.text_area("config.yaml", yaml.safe_dump(cfg.data, sort_keys=False, allow_unicode=True), height=500)
    if st.button("Save YAML", disabled=read_only()):
        try:
            cfg.data = yaml.safe_load(raw)
            cfg.save()
            st.success("Saved.")
        except yaml.YAMLError as e:
            st.error(f"Invalid YAML: {e}")

st.subheader("Accounts you may need")
st.markdown(
    """
* **Copernicus Climate Data Store** (ERA5 / ERA5-Land): create an account, accept the ERA5-Land licence,
  and put your token in `~/.cdsapirc` (Windows: `C:\\Users\\<you>\\.cdsapirc`):
  ```
  url: https://cds.climate.copernicus.eu/api
  key: <your-personal-access-token>
  ```
* **Google Earth Engine** (DSM, Sentinel-2 NDVI, CHIRPS): run `earthengine authenticate` once and set `gee.project`.
* **MODIS HDF processing** needs GDAL with the HDF4 driver (included in `environment.yml`).
"""
)

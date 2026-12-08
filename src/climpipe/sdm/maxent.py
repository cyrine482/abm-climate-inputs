"""MaxEnt species distribution models (elapid) for the leishmaniasis reservoirs
Psammomys obesus and Meriones shawi in Sidi Bouzid.

Origins: SDM.ipynb + sdm_with_qml_output.ipynb (merged; soil layers are now just
extra names in sdm.predictors).

Per species, in sdm.out_dir:
    <Species>_suitability.tif        cloglog suitability 0-1 (GeoTIFF, region CRS)
    <Species>_suitability.qml        QGIS style
    <Species>_map_with_legend.png    map with occurrences, colour bar, north arrow, LOO-AUC
    <Species>_partial_dependence.png
    <Species>_model.ela
sdm_summary.csv                      n points used, LOO-AUC per species

FIXES vs. the notebooks:
  * Land cover is a CATEGORY (ESA WorldCover class codes). It was fed to MaxEnt
    as a continuous number (class 60 "greater than" class 40...). It is now
    passed as categorical (sdm.categorical).
  * Duplicate presences in the same pixel (e.g. Rmilia/Fayedh share coordinates,
    the paired dumpsite/chenopod rows, the repeated 35.46/9.36 site) inflate the
    weight of those sites and the LOO-AUC. With thin_to_one_per_cell: true only
    one presence per pixel is kept per species.
  * Background sampling is reproducible (random_seed).
  * Presences dropped because they fall on nodata are reported.
"""

from __future__ import annotations

import warnings

import numpy as np

from ..utils import log
from .qgis_style import write_suitability_qml

warnings.filterwarnings("ignore")


def raster_stack(cfg):
    s = cfg.section("sdm")
    layers_dir = cfg.path(s["layers_dir"])
    paths, missing = [], []
    for name in s["predictors"]:
        p = layers_dir / f"{name}.tif"
        (paths if p.exists() else missing).append(p)
    log.info("Predictors:")
    for p in paths:
        log.info(f"  [OK]      {p.stem}")
    for p in missing:
        log.info(f"  [MISSING] {p.stem}  ({p})")
    if missing:
        raise SystemExit("Some predictors are missing. Run 'align-layers' or remove them from sdm.predictors.")
    return [str(p) for p in paths], [p.stem for p in paths]


def load_occurrences(path):
    import geopandas as gpd
    import pandas as pd

    df = pd.read_csv(path)
    for col in ("lat", "lon", "species"):
        if col not in df.columns:
            raise SystemExit(f"Occurrence CSV needs a '{col}' column: {path}")
    return gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df["lon"], df["lat"]), crs="EPSG:4326")


def thin_to_cells(gdf, raster_path):
    """Keep one point per raster pixel."""
    import rasterio

    with rasterio.open(raster_path) as src:
        rows, cols = rasterio.transform.rowcol(src.transform, gdf.geometry.x.values, gdf.geometry.y.values)
    key = np.array(rows) * 1_000_000 + np.array(cols)
    keep = ~gdf.assign(_k=key).duplicated("_k").values
    return gdf[keep]


def loo_auc(x, y, categorical_idx, params, n_bg_test, seed):
    """Leave-one-out over presences; each held-out presence vs. a background sample."""
    import elapid as ela
    import pandas as pd
    from sklearn import metrics

    pres = x[y == 1].reset_index(drop=True)
    bg = x[y == 0].reset_index(drop=True)
    true, pred = [], []
    for i in range(len(pres)):
        x_train = pd.concat([pres.drop(index=i), bg], ignore_index=True)
        y_train = np.r_[np.ones(len(pres) - 1), np.zeros(len(bg))]
        bg_test = bg.sample(n=min(len(bg), n_bg_test), random_state=seed + i)
        x_test = pd.concat([pres.iloc[[i]], bg_test], ignore_index=True)
        m = ela.MaxentModel(**params)
        m.fit(x_train, y_train, categorical=categorical_idx or None)
        pred.extend(m.predict(x_test))
        true.extend(np.r_[1, np.zeros(len(bg_test))])
    return metrics.roc_auc_score(true, pred)


def export_map(species, raster_path, presence_gdf, auc, out_png):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import rasterio

    with rasterio.open(raster_path) as src:
        suit = src.read(1, masked=True)
        b, crs = src.bounds, src.crs
    suit = np.ma.masked_where(suit < 0, suit)
    fig, ax = plt.subplots(figsize=(10, 8), dpi=200)
    im = ax.imshow(suit, extent=[b.left, b.right, b.bottom, b.top], cmap="viridis", vmin=0, vmax=1, origin="upper")
    presence_gdf.to_crs(crs).plot(ax=ax, color="red", edgecolor="black", markersize=45,
                                  label="Occurrence records", zorder=5)
    cbar = fig.colorbar(im, ax=ax, fraction=0.036, pad=0.04)
    cbar.set_label("Habitat suitability (cloglog)", fontsize=11, fontweight="bold")
    ax.set_title(f"MaxEnt SDM: {species}\nSidi Bouzid Governorate, Tunisia", fontsize=13, fontweight="bold")
    ax.text(0.02, 0.03, f"LOO-AUC: {auc:.3f}", transform=ax.transAxes, fontsize=10,
            bbox=dict(boxstyle="round,pad=0.3", facecolor="white", alpha=0.8))
    ax.annotate("N", xy=(0.95, 0.93), xytext=(0.95, 0.85), xycoords="axes fraction",
                arrowprops=dict(facecolor="black", width=2, headwidth=8),
                ha="center", va="center", fontsize=12, fontweight="bold")
    ax.legend(loc="upper left", frameon=True, facecolor="white", framealpha=0.9)
    ax.set_xlabel("Easting (m)")
    ax.set_ylabel("Northing (m)")
    ax.grid(True, linestyle="--", alpha=0.3)
    fig.savefig(out_png, bbox_inches="tight")
    plt.close(fig)


def fit_species(cfg, species, presence, raster_paths, labels, raster_crs):
    import elapid as ela
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    s = cfg.section("sdm")
    out_dir = cfg.path(s["out_dir"])
    seed = int(s.get("random_seed", 42))
    log.info(f"{'=' * 60}\n{species}: {len(presence)} occurrence rows")

    pres = presence.to_crs(raster_crs)
    if s.get("thin_to_one_per_cell", True):
        before = len(pres)
        pres = thin_to_cells(pres, raster_paths[0])
        if len(pres) < before:
            log.info(f"  thinned to one point per pixel: {before} -> {len(pres)}")

    np.random.seed(seed)
    background = ela.sample_raster(raster_paths[0], count=int(s.get("n_background", 10000)))
    merged = ela.stack_geodataframes(pres, background, add_class_label=True)
    annotated = ela.annotate(merged, raster_paths, labels=labels, drop_na=True, quiet=True)
    x = annotated[labels].astype("float64")
    y = annotated["class"].values
    n_pres = int((y == 1).sum())
    if n_pres < len(pres):
        log.info(f"  {len(pres) - n_pres} presence(s) dropped: outside the layers or on nodata")
    if n_pres < 10:
        log.info(f"  CAUTION: {n_pres} presences. Treat this model as exploratory, not validated.")
    if n_pres < 3:
        log.info("  Not enough presences to fit a model, skipped.")
        return None

    cat_idx = [labels.index(c) for c in s.get("categorical", []) if c in labels]
    params = dict(transform=s.get("transform", "cloglog"), beta_multiplier=float(s.get("beta_multiplier", 2.5)))
    model = ela.MaxentModel(**params)
    model.fit(x, y, categorical=cat_idx or None)

    auc = loo_auc(x, y, cat_idx, params, int(s.get("loo_background_sample", 200)), seed)
    log.info(f"  Leave-one-out AUC: {auc:.3f}  (0.5 = random; >0.7 usually considered useful)")

    stem = species.replace(" ", "_")
    try:
        fig, _ = model.partial_dependence_plot(x, labels=labels, dpi=100)
        fig.suptitle(f"{species} - partial dependence")
        fig.tight_layout()
        fig.savefig(out_dir / f"{stem}_partial_dependence.png")
        plt.close(fig)
    except Exception as e:
        log.info(f"  (partial dependence plot skipped: {e})")

    out_raster = out_dir / f"{stem}_suitability.tif"
    ela.apply_model_to_rasters(model, raster_paths, str(out_raster), quiet=True)
    write_suitability_qml(out_dir / f"{stem}_suitability.qml")
    export_map(species, out_raster, presence, auc, out_dir / f"{stem}_map_with_legend.png")
    ela.save_object(model, str(out_dir / f"{stem}_model.ela"))
    log.info(f"  -> {out_raster.name}, .qml, map PNG, model")
    return dict(species=species, n_rows=len(presence), n_presences_used=n_pres, loo_auc=round(auc, 3),
                raster=str(out_raster))


def run(cfg) -> None:
    import pandas as pd
    import rasterio

    s = cfg.section("sdm")
    out_dir = cfg.path(s["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    raster_paths, labels = raster_stack(cfg)
    with rasterio.open(raster_paths[0]) as ref:
        crs = ref.crs
    occ = load_occurrences(cfg.path(s["occurrences"]))
    species_list = s.get("species") or list(occ["species"].unique())

    results = []
    for sp in species_list:
        r = fit_species(cfg, sp, occ[occ["species"] == sp], raster_paths, labels, crs)
        if r:
            results.append(r)
    if results:
        df = pd.DataFrame(results)
        df.to_csv(out_dir / "sdm_summary.csv", index=False)
        log.info(f"{'=' * 60}\nSummary\n{df.to_string(index=False)}")
    log.info(f"All outputs in {out_dir}")

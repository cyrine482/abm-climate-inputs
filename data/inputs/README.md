# Input files you provide

| File | Used by | Notes |
|---|---|---|
| `sidi_bouzid_occurrence_for_SDM.csv` | `sdm` | columns `species, lat, lon` (+ metadata). Included. |
| `boundaries/Gouvernorat_Sidi_Bouzid.shp` (+ .shx .dbf .prj) | region extent | any CRS. Optional: `region.bbox_wgs84` is used if absent. |
| `worldcover_sidi_bouzid_clip.tif` | `align-layers` (land cover) | ESA WorldCover clipped to the region. |

Everything else is downloaded or produced by the pipeline into `data/raw`, `data/processed`,
`data/layers` and `data/outputs` (all git-ignored).

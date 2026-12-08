"""QGIS style (.qml) for 0-1 habitat suitability rasters (from sdm_with_qml_output.ipynb)."""

from __future__ import annotations

from pathlib import Path

BREAKS = [
    (0.00, "#440154", "0.00 - Unsuitable"),
    (0.20, "#3b528b", "0.20 - Low suitability"),
    (0.40, "#21908c", "0.40 - Moderate suitability"),
    (0.60, "#5dc963", "0.60 - High suitability"),
    (0.80, "#fde725", "0.80 - Very high suitability"),
    (1.00, "#f0f921", "1.00 - Optimal"),
]


def suitability_qml(breaks=BREAKS) -> str:
    items = "\n".join(f'          <item value="{v}" color="{c}" label="{lab}" alpha="255"/>' for v, c, lab in breaks)
    return f"""<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>
<qgis version="3.0.0" styleCategories="AllStyleCategories">
  <pipe>
    <rasterrenderer type="singlebandpseudocolor" opacity="1" alphaBand="-1" band="1" classificationMin="0" classificationMax="1">
      <rasterTransparency/>
      <minMaxOrigin>
        <limits>None</limits>
        <extent>WholeRaster</extent>
        <statAccuracy>Estimated</statAccuracy>
        <cumulativeCutLower>0.02</cumulativeCutLower>
        <cumulativeCutUpper>0.98</cumulativeCutUpper>
      </minMaxOrigin>
      <rastershader>
        <colorrampshader colorRampType="INTERPOLATED" classificationMode="1" clip="0">
          <colorramp type="gradient" name="[custom]">
            <prop k="color1" v="68,1,84,255"/>
            <prop k="color2" v="240,249,33,255"/>
          </colorramp>
{items}
        </colorrampshader>
      </rastershader>
    </rasterrenderer>
    <brightnesscontrast brightness="0" contrast="0"/>
    <huesaturation grayscaleMode="0" saturation="0" colorizeStrength="100" colorizeOn="0" colorizeRed="255" colorizeGreen="0" colorizeBlue="0"/>
    <rasterresampler maxOversampling="2"/>
  </pipe>
  <blendMode>0</blendMode>
</qgis>
"""


def write_suitability_qml(path: str | Path) -> Path:
    path = Path(path)
    path.write_text(suitability_qml(), encoding="utf-8")
    return path

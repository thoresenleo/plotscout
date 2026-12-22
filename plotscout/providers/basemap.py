# SPDX-License-Identifier: GPL-3.0-or-later
"""basemap.at web tiles for finding a site. Preview only, never a run input."""

from dataclasses import dataclass

ATTRIBUTION = "Data source: basemap.at"
HOME_URL = "https://basemap.at/"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
TILE_ROOT = "https://mapsneu.wien.gv.at/basemap"


@dataclass(frozen=True, slots=True)
class BaseMap:
    """One layer of the basemap.at WMTS capabilities (matrix set google3857)."""

    map_id: str
    layer: str
    style: str
    extension: str
    max_zoom: int

    @property
    def uri(self) -> str:
        """Return a QGIS XYZ source. WMTS rows are Y and columns are X."""
        url = f"{TILE_ROOT}/{self.layer}/{self.style}/google3857/{{z}}/{{y}}/{{x}}.{self.extension}"
        return f"type=xyz&url={url}&zmin=0&zmax={self.max_zoom}"


STREETS = BaseMap("streets", "geolandbasemap", "normal", "png", 19)
ORTHOPHOTO = BaseMap("orthophoto", "bmaporthofoto30cm", "normal", "jpeg", 19)
RELIEF = BaseMap("relief", "bmapgelaende", "grau", "jpeg", 17)
BASE_MAPS = (STREETS, ORTHOPHOTO, RELIEF)

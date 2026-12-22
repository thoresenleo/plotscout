# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded requests and dataset identifiers for TIRIS."""

from dataclasses import dataclass
from math import ceil, floor, isfinite
from urllib.parse import urlencode

from ..contracts import DatasetSpec, RunError, RunErrorCode, RunRequest, TerrainAnalysis

ATTRIBUTION = "Datenquelle: Land Tirol - data.tirol.gv.at"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
REGION_ID = "at-tyrol"
FEATURE_ROOT = "https://services3.arcgis.com/hG7UfxX49PQ8XkXh/arcgis/rest/services"

TERRAIN = DatasetSpec(
    region_id=REGION_ID,
    dataset_id="tiris-dtm",
    source_url="https://gis.tirol.gv.at/arcgis/services/Service_Public/terrain/MapServer/WCSServer",
    catalog_url="https://www.data.gv.at/datasets/0454f5f3-1d8c-464e-847d-541901eb021a",
    attribution=ATTRIBUTION,
    license_url=LICENSE_URL,
)
SURFACE = DatasetSpec(
    REGION_ID, "tiris-dsm", TERRAIN.source_url, TERRAIN.catalog_url, ATTRIBUTION, LICENSE_URL,
)
BUILDINGS = DatasetSpec(
    REGION_ID, "tiris-buildings", f"{FEATURE_ROOT}/Gebaeude/FeatureServer/0/query",
    "https://www.data.gv.at/datasets/ac74b38e-57cd-4c8c-8fea-c397da185fcf",
    ATTRIBUTION, LICENSE_URL,
)
ROADS = DatasetSpec(
    REGION_ID, "tiris-roads", f"{FEATURE_ROOT}/Verkehrswege/FeatureServer/0/query",
    "https://www.datahub.tirol/leistungen/datenkatalog%26genericpageid%3D4531",
    ATTRIBUTION, LICENSE_URL,
)
# Planning layers. The cadastre originates from the federal survey office (BEV).
CADASTRE_ATTRIBUTION = f"Kataster: © BEV; {ATTRIBUTION}"
PARCELS = DatasetSpec(
    REGION_ID, "tiris-parcels",
    "https://gis.tirol.gv.at/arcgis/rest/services/Service_Public/ogd_basis/MapServer/25/query",
    "https://www.data.gv.at/datasets/bev-datenthema-flurstuecke-grundstuecke-katasterparzellen",
    CADASTRE_ATTRIBUTION, LICENSE_URL,
)
ZONING = DatasetSpec(
    REGION_ID, "tiris-zoning", f"{FEATURE_ROOT}/FLW_Flaechenwidmung/FeatureServer/0/query",
    "https://www.data.gv.at/datasets/ae90dd7e-79c9-48aa-b685-732b357e9246",
    ATTRIBUTION, LICENSE_URL,
)
_HAZARD_CATALOG = "https://www.data.gv.at/datasets/35d837e3-65b1-47d1-a167-00aea3e8e13f"
FLOOD_ZONES = DatasetSpec(
    REGION_ID, "tiris-flood-zones", f"{FEATURE_ROOT}/Gefahrenzonen/FeatureServer/0/query",
    _HAZARD_CATALOG, ATTRIBUTION, LICENSE_URL,
)
FLOOD_AREAS = DatasetSpec(
    REGION_ID, "tiris-flood-areas", f"{FEATURE_ROOT}/Funktionsbereiche/FeatureServer/0/query",
    _HAZARD_CATALOG, ATTRIBUTION, LICENSE_URL,
)
VECTOR_DATASETS = (BUILDINGS, ROADS, PARCELS, ZONING, FLOOD_ZONES, FLOOD_AREAS)
# Inputs of the sun and shadow calculation: the elevation models with the
# surroundings of the study area, and a coarse terrain for the mountain skyline.
SUN_TERRAIN = DatasetSpec(
    REGION_ID, "tiris-sun-dtm", TERRAIN.source_url, TERRAIN.catalog_url, ATTRIBUTION, LICENSE_URL,
)
SUN_SURFACE = DatasetSpec(
    REGION_ID, "tiris-sun-dsm", TERRAIN.source_url, TERRAIN.catalog_url, ATTRIBUTION, LICENSE_URL,
)
HORIZON = DatasetSpec(
    REGION_ID, "tiris-horizon", TERRAIN.source_url, TERRAIN.catalog_url, ATTRIBUTION, LICENSE_URL,
)
SUN_DATASETS = (SUN_TERRAIN, SUN_SURFACE, HORIZON)
ORTHOPHOTO = DatasetSpec(
    REGION_ID, "tiris-orthophoto",
    "https://gis.tirol.gv.at/arcgis/services/Service_Public/orthofoto/MapServer/WCSServer",
    "https://www.data.gv.at/datasets/35691b6c-9ed7-4517-b4b3-688b0569729a",
    ATTRIBUTION, LICENSE_URL, 0.2,
)
DATASETS = {
    spec.dataset_id: spec
    for spec in (TERRAIN, SURFACE, *VECTOR_DATASETS, ORTHOPHOTO, *SUN_DATASETS)
}
ORTHOPHOTO_RESOLUTIONS_M = (0.2, 0.5, 1.0, 2.0)
TERRAIN_RESOLUTIONS_M = (0.5, 1.0, 2.0, 5.0, 10.0)
SUN_RESOLUTIONS_M = (0.5, 1.0, 2.0, 5.0)
# Surroundings whose buildings and trees can shade the study area.
SUN_BUFFER_M = 200
# Mountains within this distance of the site centre can hide the sun.
HORIZON_RADIUS_M = 10_000
HORIZON_RESOLUTION_M = 20.0
# WCS coverage ids. 1 is the statewide 5 m model. The 0.5 m model is split
# into a western (7, native EPSG:31254) and an eastern (9, EPSG:31255) part.
TERRAIN_5M_COVERAGE = "1"
TERRAIN_WEST_COVERAGE = "7"
TERRAIN_EAST_COVERAGE = "9"
WEST_COVERAGE_BOUNDS = (-18750.25, 179999.75, 110000.25, 275000.25)
# The surface model (with buildings and trees) is published the same way.
SURFACE_5M_COVERAGE = "2"
SURFACE_WEST_COVERAGE = "8"
SURFACE_EAST_COVERAGE = "10"
SURFACE_WEST_COVERAGE_BOUNDS = (-18613.75, 180014.25, 110000.25, 274008.75)
TERMS_URL = "https://www.tirol.gv.at/data/nutzungsbedingungen/"
HORIZONTAL_CRS = "EPSG:31254"
VERTICAL_CRS = "EPSG:5778"
# Outer edges of the pixel centers in the provider's DescribeCoverage envelope.
COVERAGE_BOUNDS = (-18755, 167800, 202160, 293570)
# Terrain budgets. Four million cells cover about 1 km² at 0.5 m.
MAX_DIMENSION = 4096
MAX_PIXELS = 4_000_000
MAX_BYTES = 20 * 1024 * 1024
TERRAIN_TIMEOUT_MS = 60_000
REQUEST_TIMEOUT_MS = 25_000
MARGIN_CELLS = 1
ORTHOPHOTO_MAX_BYTES = 20 * 1024 * 1024
FEATURE_MAX_BYTES = 12 * 1024 * 1024
FEATURE_MAX_COUNT = 5000
FEATURE_PAGE_SIZE = 200
FEATURE_TIMEOUT_MS = 75_000


@dataclass(frozen=True, slots=True)
class TerrainQuery:
    url: str
    bounds: tuple[float, float, float, float]
    width: int
    height: int
    resolution_m: float = 5
    coverage: str = TERRAIN_5M_COVERAGE


@dataclass(frozen=True, slots=True)
class FeatureQuery:
    endpoint: str
    spec: DatasetSpec
    bounds: tuple[float, float, float, float]

    @property
    def where(self) -> str:
        return "OBJEKT LIKE 'S-%'" if self.spec == ROADS else "1=1"

    @property
    def url(self) -> str:
        return _url(self.endpoint, {
            "f": "json", "where": self.where, "returnIdsOnly": "true",
            "geometry": _bbox(self.bounds), "geometryType": "esriGeometryEnvelope",
            "spatialRel": "esriSpatialRelIntersects", "inSR": 31254,
        })

    def page_url(self, ids: list[int]) -> str:
        return _url(self.endpoint, {
            "f": "geojson", "objectIds": ",".join(map(str, ids)),
            "outFields": "*", "outSR": 4326, "returnZ": "false", "returnM": "false",
            "where": self.where,
        })


def _bbox(bounds: tuple[float, float, float, float]) -> str:
    return ",".join(format(value, ".15g") for value in bounds)


def _url(endpoint: str, params: dict) -> str:
    return f"{endpoint}?{urlencode(params)}"


def validate_request(request: RunRequest) -> None:
    bounds = request.study_area.bounds
    if (
        request.region_id != REGION_ID
        or not request.dataset_ids
        or not set(request.dataset_ids).issubset(DATASETS)
        or len(set(request.dataset_ids)) != len(request.dataset_ids)
        or request.study_area.crs_auth_id != HORIZONTAL_CRS
        or not request.output_directory.is_absolute()
        or not all(isfinite(coordinate) for coordinate in bounds)
        or request.terrain_resolution_m not in TERRAIN_RESOLUTIONS_M
        or request.sun_resolution_m not in SUN_RESOLUTIONS_M
        or not set(request.mesh_formats).issubset(("obj", "stl"))
        or request.plan_paper not in ("", "A4", "A3")
        or not set(request.analyses).issubset(TerrainAnalysis)
        or len(set(request.analyses)) != len(request.analyses)
        or (
            TerrainAnalysis.CONTOURS in request.analyses
            and (not isfinite(request.contour_interval_m) or request.contour_interval_m <= 0)
        )
    ):
        raise RunError(RunErrorCode.INVALID_REQUEST)
    if (
        request.analyses and TERRAIN.dataset_id not in request.dataset_ids
        or request.figure_ground and BUILDINGS.dataset_id not in request.dataset_ids
        or request.mesh_formats and TERRAIN.dataset_id not in request.dataset_ids
        or request.building_heights and not {
            TERRAIN.dataset_id, SURFACE.dataset_id, BUILDINGS.dataset_id,
        }.issubset(request.dataset_ids)
        or request.dxf and not (
            TerrainAnalysis.CONTOURS in request.analyses
            or {spec.dataset_id for spec in VECTOR_DATASETS} & set(request.dataset_ids)
        )
    ):
        raise RunError(RunErrorCode.DEPENDENCY)
    if request.building_heights and request.terrain_resolution_m > 1:
        raise RunError(RunErrorCode.HEIGHT_RESOLUTION)
    xmin, ymin, xmax, ymax = bounds
    if xmin >= xmax or ymin >= ymax:
        raise RunError(RunErrorCode.INVALID_REQUEST)


def surface_query(request: RunRequest, endpoint: str = SURFACE.source_url) -> TerrainQuery:
    """The same grid as the terrain, from the surface model coverages."""
    return terrain_query(request, endpoint, surface=True)


def terrain_query(
    request: RunRequest, endpoint: str = TERRAIN.source_url, *, surface: bool = False
) -> TerrainQuery:
    """Snap outward to the source grid and include a mask-processing margin."""
    validate_request(request)
    return _elevation_query(
        request.study_area.bounds, request.terrain_resolution_m, endpoint, surface
    )


def sun_query(
    request: RunRequest, endpoint: str = SUN_TERRAIN.source_url, *, surface: bool = False
) -> TerrainQuery:
    """Terrain or surface model with the surroundings that can cast shadows."""
    validate_request(request)
    xmin, ymin, xmax, ymax = request.study_area.bounds
    return _elevation_query(
        (xmin - SUN_BUFFER_M, ymin - SUN_BUFFER_M, xmax + SUN_BUFFER_M, ymax + SUN_BUFFER_M),
        request.sun_resolution_m, endpoint, surface,
    )


def horizon_query(request: RunRequest, endpoint: str = HORIZON.source_url) -> TerrainQuery:
    """Coarse terrain around the site centre for the distant skyline.

    The centre is rounded to 100 m, so that neighbouring studies reuse the cache.
    Cells outside the Tyrol coverage come back empty.
    """
    validate_request(request)
    xmin, ymin, xmax, ymax = request.study_area.bounds
    x, y = (round(value / 100) * 100 for value in ((xmin + xmax) / 2, (ymin + ymax) / 2))
    west, south, east, north = COVERAGE_BOUNDS
    if not (west < x < east and south < y < north):
        raise RunError(RunErrorCode.NO_COVERAGE)
    step, radius = HORIZON_RESOLUTION_M, HORIZON_RADIUS_M
    bounds = (
        x - min(radius, floor((x - west) / step) * step),
        y - min(radius, floor((y - south) / step) * step),
        x + min(radius, floor((east - x) / step) * step),
        y + min(radius, floor((north - y) / step) * step),
    )
    width = round((bounds[2] - bounds[0]) / step)
    height = round((bounds[3] - bounds[1]) / step)
    return _wcs_query(endpoint, bounds, width, height, step, TERRAIN_5M_COVERAGE)


def _elevation_query(
    area: tuple[float, float, float, float], step: float, endpoint: str, surface: bool
) -> TerrainQuery:
    """Cell centres sit on multiples of the step, where the source models have
    theirs. Edges on those multiples would shift the terrain by half a cell.
    """
    xmin, ymin, xmax, ymax = area
    half = step / 2
    left = floor((xmin + half) / step) - MARGIN_CELLS
    bottom = floor((ymin + half) / step) - MARGIN_CELLS
    right = ceil((xmax + half) / step) + MARGIN_CELLS
    top = ceil((ymax + half) / step) + MARGIN_CELLS
    width, height = right - left, top - bottom
    if max(width, height) > MAX_DIMENSION or width * height > MAX_PIXELS:
        raise RunError(RunErrorCode.REQUEST_LIMIT)
    west, south, east, north = COVERAGE_BOUNDS
    if xmax <= west or xmin >= east or ymax <= south or ymin >= north:
        raise RunError(RunErrorCode.NO_COVERAGE)
    snapped = tuple(index * step - half for index in (left, bottom, right, top))
    if step >= 5:
        coverage = SURFACE_5M_COVERAGE if surface else TERRAIN_5M_COVERAGE
    else:
        west, south, east, north = (
            SURFACE_WEST_COVERAGE_BOUNDS if surface else WEST_COVERAGE_BOUNDS
        )
        inside = west <= xmin and south <= ymin and xmax <= east and ymax <= north
        if surface:
            coverage = SURFACE_WEST_COVERAGE if inside else SURFACE_EAST_COVERAGE
        else:
            coverage = TERRAIN_WEST_COVERAGE if inside else TERRAIN_EAST_COVERAGE
    return _wcs_query(endpoint, snapped, width, height, step, coverage)


def orthophoto_query(request: RunRequest, endpoint: str = ORTHOPHOTO.source_url) -> TerrainQuery:
    step = request.orthophoto_resolution_m
    if step not in ORTHOPHOTO_RESOLUTIONS_M:
        raise RunError(RunErrorCode.INVALID_REQUEST)
    xmin, ymin, xmax, ymax = request.study_area.bounds
    left, bottom = floor(xmin / step), floor(ymin / step)
    right, top = ceil(xmax / step), ceil(ymax / step)
    width, height = right - left, top - bottom
    if max(width, height) > 4096 or width * height > 4_000_000:
        raise RunError(RunErrorCode.ORTHOPHOTO_LIMIT)
    return _wcs_query(endpoint, (left * step, bottom * step, right * step, top * step),
                      width, height, step)


def _wcs_query(endpoint, bounds, width, height, step, coverage="1") -> TerrainQuery:
    url = _url(endpoint, {
        "SERVICE": "WCS",
        "VERSION": "1.0.0",
        "REQUEST": "GetCoverage",
        "COVERAGE": coverage,
        "CRS": HORIZONTAL_CRS,
        "RESPONSE_CRS": HORIZONTAL_CRS,
        "BBOX": _bbox(bounds),
        "WIDTH": width,
        "HEIGHT": height,
        "FORMAT": "GeoTIFF",
    })
    return TerrainQuery(url, bounds, width, height, step, coverage)

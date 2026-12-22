# SPDX-License-Identifier: GPL-3.0-or-later
"""Reproject and clip the verified TIRIS feature snapshot."""

from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from osgeo import gdal, ogr
from qgis.core import QgsCoordinateTransformContext

from ..analysis.model import AnalysisError, GeometryInput, VectorSource
from ..analysis.vector import clip_vector, generate_schwarzplan
from ..contracts import RunError, RunErrorCode, RunRequest
from ..providers.tirol import (
    BUILDINGS, FEATURE_MAX_BYTES, FEATURE_MAX_COUNT, FLOOD_AREAS, FLOOD_ZONES, HORIZONTAL_CRS,
    PARCELS, ROADS, ZONING, FeatureQuery,
)
from .model import MODIFICATIONS, DatasetOutput, LayerFile

_PROCESSING = (
    "Reprojected to the working CRS, repaired geometry where needed and "
    "intersected with the selected polygon. Completeness within the area "
    "is unknown. A layer with zero features represents an empty intersection."
)
# Layer role, geometry description and any dataset-specific warning.
_LAYERS = {
    BUILDINGS: ("buildings", "Roof outlines", ""),
    ROADS: ("roads", "Road and path centerlines", ""),
    PARCELS: (
        "parcels", "Cadastral parcels",
        "Not a legal boundary survey. The land register and the surveying office apply.",
    ),
    ZONING: (
        "zoning", "Zoning plan areas",
        "Information only. The municipality's approved zoning plan applies.",
    ),
    FLOOD_ZONES: (
        "flood_zones", "Flood hazard zones of the federal hydraulic engineering service",
        "River floods only; torrent and avalanche zones are not included. "
        "An empty layer does not mean that a site is safe.",
    ),
    FLOOD_AREAS: (
        "flood_areas", "Flood function areas of the federal hydraulic engineering service",
        "River floods only; torrent and avalanche zones are not included. "
        "An empty layer does not mean that a site is safe.",
    ),
}


def _copy_whole(source: Path, request: RunRequest, path: Path, name: str, canceled) -> int:
    """Keep complete parcels that overlap the area: cut edges would look like boundaries."""
    area = ogr.CreateGeometryFromWkb(request.study_area.geometry_wkb)
    with gdal.OpenEx(str(source), gdal.OF_VECTOR) as vector:
        layer = vector.GetLayerByName("source")
        with ogr.GetDriverByName("GPKG").CreateDataSource(str(path)) as target:
            output = target.CreateLayer(name, layer.GetSpatialRef(), ogr.wkbMultiPolygon)
            definition = layer.GetLayerDefn()
            for index in range(definition.GetFieldCount()):
                output.CreateField(definition.GetFieldDefn(index))
            count = 0
            for feature in layer:
                if canceled():
                    break
                geometry = feature.GetGeometryRef()
                if geometry is None or geometry.Intersection(area).GetArea() <= 0:
                    continue
                copy = ogr.Feature(output.GetLayerDefn())
                copy.SetFrom(feature)
                output.CreateFeature(copy)
                count += 1
    return count


def write_features(
    request: RunRequest,
    query: FeatureQuery,
    source: Path,
    destination: Path,
    *,
    from_cache: bool,
    canceled: Callable[[], bool],
) -> DatasetOutput | None:
    role, description, warning = _LAYERS[query.spec]
    buildings = query.spec == BUILDINGS
    roads = query.spec == ROADS
    expected = (ogr.wkbLineString, ogr.wkbMultiLineString) if roads else (
        ogr.wkbPolygon, ogr.wkbMultiPolygon
    )
    aoi = GeometryInput(request.study_area.geometry_wkb, request.study_area.crs_auth_id)
    context = QgsCoordinateTransformContext()

    try:
        if not 0 < source.stat().st_size <= FEATURE_MAX_BYTES:
            raise RunError(RunErrorCode.INVALID_FEATURES)
        with gdal.ExceptionMgr(), ogr.ExceptionMgr(), TemporaryDirectory(dir=destination) as tmp:
            vector = gdal.OpenEx(str(source), gdal.OF_VECTOR, allowed_drivers=["GeoJSON"])
            if vector is None:
                raise RunError(RunErrorCode.INVALID_FEATURES)
            normalized = Path(tmp) / "normalized.gpkg"
            with vector:
                layer = vector.GetLayer(0)
                source_count = layer.GetFeatureCount()
                if not 0 <= source_count <= FEATURE_MAX_COUNT:
                    raise RunError(RunErrorCode.INVALID_FEATURES)
                for feature in layer:
                    if canceled():
                        return None
                    geometry = feature.GetGeometryRef()
                    if geometry is None or ogr.GT_Flatten(geometry.GetGeometryType()) not in expected:
                        raise RunError(RunErrorCode.INVALID_FEATURES)
                    if roads and (
                        feature.GetFieldIndex("OBJEKT") < 0
                        or not str(feature.GetField("OBJEKT")).startswith("S-")
                    ):
                        raise RunError(RunErrorCode.INVALID_FEATURES)
                layer.ResetReading()
                fixed = gdal.VectorTranslate(
                    str(normalized), vector, format="GPKG", layerName="source",
                    srcSRS="EPSG:4326", dstSRS=HORIZONTAL_CRS, dim="XY",
                    geometryType="MULTILINESTRING" if roads else "MULTIPOLYGON",
                    makeValid=True, preserveFID=True,
                    callback=lambda *_args: int(not canceled()),
                )
                if fixed is None:
                    raise RunError(RunErrorCode.INVALID_FEATURES)
                with fixed:
                    if fixed.GetLayer(0).GetFeatureCount() != source_count:
                        raise RunError(RunErrorCode.INVALID_FEATURES)

            path = destination / f"{role}.gpkg"
            local = VectorSource(normalized, "source")
            if query.spec == PARCELS:
                count = _copy_whole(normalized, request, path, role, canceled)
                files = [LayerFile(role, path.name, role)]
            else:
                result = clip_vector(local, aoi, path, context=context, cancelled=canceled)
                count = result.feature_count
                files = [LayerFile(role, path.name, result.layer_name)]
            if buildings and request.figure_ground:
                outline = destination / "schwarzplan.gpkg"
                figure = generate_schwarzplan(
                    local, aoi, outline, context=context, cancelled=canceled
                )
                files.append(LayerFile("figure_ground", outline.name, figure.layer_name))
    except AnalysisError as error:
        if canceled():
            return None
        code = RunErrorCode.OUTPUT if error.code in ("invalid_output", "output_exists") else (
            RunErrorCode.INVALID_FEATURES
        )
        raise RunError(code) from error
    except (OSError, RuntimeError) as error:
        if canceled():
            return None
        raise RunError(RunErrorCode.INVALID_FEATURES) from error

    detail = {
        "dataset_id": query.spec.dataset_id,
        "attribution": query.spec.attribution,
        "source": query.spec.source_url,
        "catalog": query.spec.catalog_url,
        "license": query.spec.license_url,
        "source_date": None,
        "retrieved_utc": datetime.fromtimestamp(source.stat().st_mtime, timezone.utc).isoformat(),
        "horizontal_crs": HORIZONTAL_CRS,
        "coverage": "unknown",
        "received_features": source_count,
        "feature_count": count,
        "source_cached": from_cache,
        "geometry_description": " ".join(filter(None, (f"{description}.", warning))),
        "source_filter": query.where,
        "processing": MODIFICATIONS[role] if query.spec == PARCELS else _PROCESSING,
    }
    if any(item.role == "figure_ground" for item in files):
        detail["figure_ground_processing"] = MODIFICATIONS["figure_ground"]
    return DatasetOutput(query.spec, tuple(files), detail, from_cache)

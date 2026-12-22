# SPDX-License-Identifier: GPL-3.0-or-later
"""Clip local vector data and generate figure-ground building footprints."""

from pathlib import Path

from osgeo import gdal, ogr
from qgis.core import Qgis, QgsCoordinateTransformContext, QgsGeometry

from .geometry import prepare_aoi, read_crs, read_geometry
from .model import (
    AnalysisError,
    AnalysisResult,
    CancellationCheck,
    GeometryInput,
    VectorSource,
    check_cancelled,
    staged_output,
)

MULTI_TYPES = {
    ogr.wkbPoint: (ogr.wkbMultiPoint, Qgis.GeometryType.Point),
    ogr.wkbMultiPoint: (ogr.wkbMultiPoint, Qgis.GeometryType.Point),
    ogr.wkbLineString: (ogr.wkbMultiLineString, Qgis.GeometryType.Line),
    ogr.wkbMultiLineString: (ogr.wkbMultiLineString, Qgis.GeometryType.Line),
    ogr.wkbPolygon: (ogr.wkbMultiPolygon, Qgis.GeometryType.Polygon),
    ogr.wkbMultiPolygon: (ogr.wkbMultiPolygon, Qgis.GeometryType.Polygon),
}


def clip_vector(
    source: VectorSource,
    aoi: GeometryInput,
    destination: Path,
    *,
    context: QgsCoordinateTransformContext,
    cancelled: CancellationCheck = None,
) -> AnalysisResult:
    return _clip(source, aoi, destination, "clipped", context, cancelled)


def generate_schwarzplan(
    buildings: VectorSource,
    aoi: GeometryInput,
    destination: Path,
    *,
    context: QgsCoordinateTransformContext,
    cancelled: CancellationCheck = None,
) -> AnalysisResult:
    return _clip(buildings, aoi, destination, "schwarzplan", context, cancelled)


def _clip(
    source: VectorSource,
    aoi: GeometryInput,
    destination: Path,
    name: str,
    context: QgsCoordinateTransformContext,
    cancelled: CancellationCheck,
) -> AnalysisResult:
    with (
        staged_output(destination, ".gpkg", name, cancelled) as staged,
        gdal.ExceptionMgr(),
        ogr.ExceptionMgr(),
    ):
        if source.path.suffix.lower() != ".gpkg" or not source.path.is_file():
            raise AnalysisError("invalid_vector", "Expected a local GeoPackage.")
        dataset = gdal.OpenEx(str(source.path), gdal.OF_VECTOR, allowed_drivers=["GPKG"])
        if dataset is None:
            raise AnalysisError("invalid_vector", "The GeoPackage could not be opened.")
        with dataset:
            layer = dataset.GetLayerByName(source.layer_name)
            if layer is None:
                raise AnalysisError(
                    "invalid_layer", "The requested vector layer does not exist."
                )
            layer_srs = layer.GetSpatialRef()
            if layer_srs is None:
                raise AnalysisError("invalid_crs", "The vector layer has no CRS.")
            crs_wkt = layer_srs.ExportToWkt()
            mask = prepare_aoi(aoi, read_crs(crs_wkt), context)
            count = write_clipped(layer, mask, staged, name, cancelled)
    return AnalysisResult(
        destination, name, crs_wkt, source.metadata,
        (
            ("method", "intersection"),
            ("input_layer", source.layer_name),
            ("qgis_version", Qgis.QGIS_VERSION),
            ("gdal_version", gdal.VersionInfo("RELEASE_NAME")),
        ),
        feature_count=count,
    )


def write_clipped(
    layer: ogr.Layer,
    mask: QgsGeometry,
    path: Path,
    name: str,
    cancelled: CancellationCheck,
) -> int:
    """Write same-dimensional intersections to a new GeoPackage."""
    output_type = MULTI_TYPES.get(layer.GetGeomType())
    if output_type is None:
        raise AnalysisError(
            "invalid_layer", "Expected an XY point, line or polygon layer."
        )
    ogr_type, geometry_type = output_type
    if name == "schwarzplan" and geometry_type != Qgis.GeometryType.Polygon:
        raise AnalysisError("invalid_layer", "Building footprints must be polygons.")

    bounds = mask.boundingBox()
    layer.SetSpatialFilterRect(
        bounds.xMinimum(), bounds.yMinimum(), bounds.xMaximum(), bounds.yMaximum()
    )
    engine = QgsGeometry.createGeometryEngine(mask.constGet())
    engine.prepareGeometry()
    count = 0

    driver = ogr.GetDriverByName("GPKG")
    with driver.CreateDataSource(str(path)) as output:
        options = [f"GEOMETRY_NAME={layer.GetGeometryColumn() or 'geom'}"]
        if layer.GetFIDColumn():
            options.append(f"FID={layer.GetFIDColumn()}")
        target = output.CreateLayer(name, layer.GetSpatialRef(), ogr_type, options=options)
        definition = layer.GetLayerDefn()
        for index in range(definition.GetFieldCount()):
            target.CreateField(definition.GetFieldDefn(index))

        target.StartTransaction()
        for feature in layer:
            check_cancelled(cancelled)
            original = feature.GetGeometryRef()
            if original is None or original.IsEmpty():
                continue
            geometry = read_geometry(bytes(original.ExportToWkb()))
            if not engine.intersects(geometry.constGet()):
                continue
            clipped = geometry.intersection(mask)
            if clipped.lastError():
                raise AnalysisError(
                    "intersection_failed", "The vector intersection failed."
                )
            if clipped.isEmpty():
                continue
            if (
                clipped.wkbType() == Qgis.WkbType.GeometryCollection
                and not clipped.convertGeometryCollectionToSubclass(geometry_type)
            ):
                raise AnalysisError(
                    "intersection_failed", "The result type could not be extracted."
                )
            if clipped.isEmpty() or clipped.type() != geometry_type:
                continue
            if not clipped.convertToMultiType():
                raise AnalysisError(
                    "intersection_failed", "The result could not be made multipart."
                )

            result = ogr.Feature(target.GetLayerDefn())
            result.SetFrom(feature, 0)
            result.SetGeometry(ogr.CreateGeometryFromWkb(bytes(clipped.asWkb())))
            result.SetFID(feature.GetFID())
            target.CreateFeature(result)
            count += 1
        target.CommitTransaction()
    return count

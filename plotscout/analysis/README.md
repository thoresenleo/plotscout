# Geospatial analysis

The engine works on local files and immutable geometry snapshots. The workflow supplies
a copied QGIS coordinate transform context, input provenance, caller-reserved output paths
and an optional cancellation callback. Each operation closes and stages its own result for
the output module to publish. The operations run independently of QGIS project layers.

| Analysis | Required inputs | Output |
| --- | --- | --- |
| Terrain | Local GeoTIFF band, polygon or multipolygon AOI as XY WKB with CRS, and explicit metre assumption if the band has no elevation unit | Aligned, cropped GeoTIFF with elevations in metres, selected and valid cell counts, and min/max/mean of valid selected cells |
| Contours | Same DEM and AOI, positive interval in metres and optional base elevation in metres | GeoPackage layer `contours` with XY multipart lines and `elevation_m` |
| Slope | Same DEM and AOI | GeoTIFF in degrees, using the GDAL Horn gradient |
| Aspect | Same DEM and AOI | GeoTIFF with downslope azimuth clockwise from grid north, using the GDAL Horn gradient |
| Vector clip | Named local GeoPackage layer and AOI | GeoPackage layer `clipped` in the source CRS with original attribute values and feature IDs |
| Schwarzplan | Named GeoPackage layer of building footprints and AOI | GeoPackage layer `schwarzplan` of clipped multipolygons retaining building attributes and IDs. The output module owns the solid fill style |
| Spatial measurements | XY WKB line or polygon, its CRS, and optional explicit ellipsoid | Line length or polygon area and total ring perimeter, in metres and square metres |
| Site suitability (future) | Agreed criteria, thresholds, weights, exclusions and NoData rules on an explicit common grid | Potential suitability raster with explicit exclusion and missing-data semantics, plus criterion and parameter provenance |

Site suitability is a future integration boundary to be specified when criteria and
assessment rules are available.

## Coordinate and coverage rules

- Provide a north-up square grid in a projected metre CRS and elevation samples in
  metres. Missing units require an explicit caller assumption. Unit conflicts, scaled
  bands and incompatible grids are rejected. Normalize or warp such sources upstream
  with recorded parameters. The DEM CRS is the terrain analysis grid.
- Transform the AOI into the input dataset CRS using the supplied transform context
  and XY vertices. The AOI is expected to be local, as defined by the project scope.
- Terrain results include cells selected by the GDAL rasterizer's default polygon
  pixel-centre rule. The grid remains aligned with the input. The output extent is
  the AOI pixel envelope intersected with the source grid. Output carries NaN as
  NoData. Raster cell counts cover only that intersection.
- Non-finite samples, source NoData and masked cells are invalid. Derive on the
  source grid with a one-cell halo, then mask to the AOI. Slope and aspect require
  all cells in the 3 × 3 window to be valid. Flat aspect is undefined. Contours use
  GDAL interpolation around NoData and clip the resulting lines at the exact AOI
  boundary, including holes. [GDAL slope and aspect](https://gdal.org/en/stable/programs/gdaldem.html)
- Clip keeps same-dimension intersections, including coincident lines and points
  on the boundary. A line or polygon that only touches along a lower-dimensional
  geometry produces no feature. Accept valid XY simple/multi point, line and polygon
  layers. Reject invalid geometries encountered in the candidate extent.
- Planar measurements require a projected CRS with known linear units. Set a QGIS
  ellipsoid acronym explicitly for ellipsoidal measurements. Polygon perimeters
  include exterior and interior rings. Calculations are independent of project
  units, ellipsoid settings and visibility. [PyQGIS measurement API](https://qgis.org/pyqgis/3.44/core/QgsDistanceArea.html)

## Integration

`GeometryInput` adapts from the WKB and CRS fields of `StudyArea`.
`RasterSource` and `VectorSource` adapt from provider artifacts and carry immutable
caller-provided source metadata, such as dataset ID, attribution, license and vertical
datum. The staged result returns that metadata, the analysis method and parameters,
its CRS in WKT, and coverage counts or feature counts where relevant. It carries the
GDAL and QGIS versions. The workflow owns the final artifact type and persistence.

Provide a new destination in an existing local staging directory. Raster paths use
`.tif` and vector paths use `.gpkg`. The engine publishes complete single-file results
using an exclusive rename on Windows and an exclusive hard link on other platforms.
Scratch files are removed on failure or cancellation. Use `AnalysisError.code` to map
failures to localized messages. The cancellation callback returns a Boolean and must
be safe to invoke from the analysis thread. A 4,000,000-cell working window and up
to 1,000 contour levels bound raster analysis. Acquisition limits remain with the
provider.

## Reference checks

From the repository root, run `python -m unittest discover -s tests -v` and
`python scripts/package_plugin.py`. The analysis fixtures use the QGIS runtime.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
& 'C:/Program Files/QGIS 3.44.14/bin/python-qgis-ltr.bat' -m unittest discover -s tests -v
```

The fixtures use synthetic planes, masks, boundary geometries and known measurements.
Tested on Windows with QGIS 3.44.14 Solothurn, Python 3.12.14, Qt 5.15.13 and GDAL
3.13.3. The installed TIRIS workflow exercises contours, slope and aspect on that
runtime. Non-Windows runtimes remain to be verified.

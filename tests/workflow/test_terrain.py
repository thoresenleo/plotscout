# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise TIRIS workflows without a third-party service."""

import json
import os
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import time
from urllib.parse import parse_qs, urlsplit

try:
    import qgis.core
except ModuleNotFoundError as error:
    if error.name != "qgis":
        raise
    raise unittest.SkipTest("QGIS Python is required for terrain tests") from error

import numpy as np
from osgeo import gdal, osr
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
from qgis.testing import start_app

from plotscout.cache.datasets import MAX_AGE_SECONDS, DatasetCache
from plotscout.contracts import (
    RunError, RunErrorCode, RunRequest, RunStage, StudyArea, TerrainAnalysis,
)
from plotscout.providers.tirol import (
    BUILDINGS, DATASETS, FLOOD_ZONES, ORTHOPHOTO, PARCELS, ROADS, SURFACE, TERRAIN, ZONING,
)
from plotscout.providers.tirol import FEATURE_PAGE_SIZE, orthophoto_query, terrain_query
from plotscout.workflow.download import Download
from plotscout.workflow.run import RunController

BOUNDS = (80347.5, 236567.5, 80427.5, 236647.5)
POLYGON = (
    "POLYGON ((80347.5 236567.5, 80427.5 236567.5, 80427.5 236647.5, 80347.5 236647.5, "
    "80347.5 236567.5), (80372.5 236592.5, 80372.5 236617.5, 80397.5 236617.5, 80397.5 236592.5, "
    "80372.5 236592.5))"
)
TERMINAL = {RunStage.COMPLETE, RunStage.PARTIAL, RunStage.CANCELED, RunStage.FAILED}


class FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append(self.path)
        if self.server.status is None:
            self.server.release.wait(3)
            return
        try:
            payload = self.server.payload
            if callable(payload):
                payload = payload(self.path)
            self.send_response(self.server.status)
            self.send_header("Content-Type", "image/tiff")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *_args):
        return


class TirisWorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = start_app()
        gdal.UseExceptions()

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        self.server.requests = []
        self.server.payload = b""
        self.server.status = 200
        self.server.release = Event()
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.release.set)

        self.endpoint = f"http://127.0.0.1:{self.server.server_port}/terrain"
        self.project = QgsProject()
        self.cache = DatasetCache(self.root / "cache")
        self.controller = RunController(
            self.project, self.cache.directory, self.project,
            endpoints={
                identifier: f"http://127.0.0.1:{self.server.server_port}/{identifier}"
                for identifier in DATASETS
            } | {TERRAIN.dataset_id: self.endpoint},
        )
        self.addCleanup(self._clear_project)
        self.addCleanup(self.controller.shutdown)
        geometry = QgsGeometry.fromWkt(POLYGON)
        self.request = RunRequest(
            StudyArea(bytes(geometry.asWkb()), "EPSG:31254", BOUNDS, geometry.area()),
            TERRAIN.region_id, (TERRAIN.dataset_id,), self.root / "results",
        )

    def _clear_project(self):
        self.project.clear()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def fixture(self, values: np.ndarray) -> bytes:
        query = terrain_query(self.request)
        path = self.root / "fixture.tif"
        raster = gdal.GetDriverByName("GTiff").Create(
            str(path), query.width, query.height, 1, gdal.GDT_Float32,
        )
        spatial = osr.SpatialReference()
        spatial.ImportFromEPSG(31254)
        raster.SetSpatialRef(spatial)
        step = query.resolution_m
        raster.SetGeoTransform((query.bounds[0], step, 0, query.bounds[3], 0, -step))
        raster.GetRasterBand(1).WriteArray(values)
        raster = None
        return path.read_bytes()

    def assert_files_carry_credit(self, folder: Path) -> None:
        """A single copied output keeps its credit and license."""
        for path in sorted(folder.iterdir()):
            if path.suffix == ".tif":
                with gdal.Open(str(path)) as raster:
                    self.assertEqual(
                        raster.GetMetadataItem("ATTRIBUTION"), TERRAIN.attribution, path.name
                    )
                    self.assertEqual(
                        raster.GetMetadataItem("LICENSE"), TERRAIN.license_url, path.name
                    )
            elif path.suffix == ".gpkg":
                with gdal.OpenEx(str(path), gdal.OF_VECTOR) as package:
                    name = package.GetLayer(0).GetName()
                layer = QgsVectorLayer(f"{path}|layername={name}", path.stem, "ogr")
                metadata = layer.metadata()
                self.assertEqual(metadata.rights(), [TERRAIN.attribution], path.name)
                self.assertIn(TERRAIN.license_url, metadata.abstract(), path.name)
                self.assertIn("Modified by PlotScout:", metadata.abstract(), path.name)
                del layer

    def run_job(self, *, on_download=None):
        updates = []
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)

        def update(status):
            updates.append(status)
            if status.stage == RunStage.DOWNLOAD and on_download is not None:
                QTimer.singleShot(0, on_download)
            if status.stage in TERMINAL:
                loop.quit()

        self.controller.status_changed.connect(update)
        try:
            self.controller.start(self.request)
            if not updates or updates[-1].stage not in TERMINAL:
                timer.start(30000)
                loop.exec()
        finally:
            self.controller.status_changed.disconnect(update)
        self.assertIn(updates[-1].stage, TERMINAL, updates)
        return updates

    def test_request_grid_limits_and_axis_order(self):
        query = terrain_query(self.request)
        params = parse_qs(urlsplit(query.url).query)
        self.assertEqual(params["BBOX"], ["80342.5,236562.5,80432.5,236652.5"])
        self.assertEqual(params["COVERAGE"], ["1"])
        self.assertEqual((query.width, query.height), (18, 18))
        oversized = replace(self.request.study_area, bounds=(0, 0, 30000, 50))
        with self.assertRaises(RunError) as caught:
            terrain_query(replace(self.request, study_area=oversized))
        self.assertEqual(caught.exception.code, RunErrorCode.REQUEST_LIMIT)
        outside = replace(self.request.study_area, bounds=(0, 0, 10, 10))
        with self.assertRaises(RunError) as caught:
            terrain_query(replace(self.request, study_area=outside))
        self.assertEqual(caught.exception.code, RunErrorCode.NO_COVERAGE)

    def test_every_resolution_centres_cells_on_the_source_grid(self):
        for step, coverage in ((0.5, "7"), (1.0, "7"), (2.0, "7"), (5.0, "1"), (10.0, "1")):
            query = terrain_query(replace(self.request, terrain_resolution_m=step))
            self.assertEqual(query.coverage, coverage, step)
            self.assertEqual(parse_qs(urlsplit(query.url).query)["COVERAGE"], [coverage])
            left, bottom, right, top = query.bounds
            for edge in (left, bottom, right, top):
                self.assertEqual((edge + step / 2) % step, 0, step)
            self.assertEqual((right - left, top - bottom),
                             (query.width * step, query.height * step))
            xmin, ymin, xmax, ymax = self.request.study_area.bounds
            self.assertTrue(left <= xmin - step / 2 and bottom <= ymin - step / 2, step)
            self.assertTrue(right >= xmax + step / 2 and top >= ymax + step / 2, step)

    def test_fine_terrain_outside_the_western_model_uses_the_eastern_one(self):
        east = replace(self.request.study_area, bounds=(155286, 258523, 155386, 258623))
        request = replace(self.request, study_area=east, terrain_resolution_m=1.0)
        self.assertEqual(terrain_query(request).coverage, "9")
        self.assertEqual(terrain_query(replace(request, terrain_resolution_m=5.0)).coverage, "1")

    def test_fine_resolution_limits_and_unknown_resolution(self):
        area = replace(self.request.study_area, bounds=(81000, 240000, 83100, 242100))
        request = replace(self.request, study_area=area, terrain_resolution_m=0.5)
        with self.assertRaises(RunError) as caught:
            terrain_query(request)
        self.assertEqual(caught.exception.code, RunErrorCode.REQUEST_LIMIT)
        self.assertEqual(terrain_query(replace(request, terrain_resolution_m=2.0)).width, 1053)
        with self.assertRaises(RunError) as caught:
            terrain_query(replace(self.request, terrain_resolution_m=0.25))
        self.assertEqual(caught.exception.code, RunErrorCode.INVALID_REQUEST)

    def test_half_metre_terrain_run_records_grid_and_puts_results_on_top(self):
        self.request = replace(
            self.request, terrain_resolution_m=0.5, analyses=(TerrainAnalysis.SLOPE,),
        )
        query = terrain_query(self.request)
        self.server.payload = self.fixture(
            np.full((query.height, query.width), 600, dtype=np.float32)
        )
        self.project.layerTreeRoot().addGroup("Base map")
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        with gdal.Open(str(result.output)) as raster:
            self.assertEqual(raster.GetGeoTransform()[1], 0.5)
        provenance = json.loads(result.output.with_name("source.json").read_text("utf-8"))
        self.assertEqual(provenance["resolution_m"], 0.5)
        self.assertEqual(provenance["source_coverage"], "7")
        self.assertEqual(self.project.layerTreeRoot().children()[0].name(), "PlotScout")
        self.assertIn("0.5 m", " ".join(
            layer.name() for layer in self.project.mapLayers().values()
        ).replace(",", "."))

    def test_geo_tiff_mask_metadata_project_and_offline_repeat(self):
        self.server.payload = self.fixture(np.full((18, 18), 600, dtype=np.float32))
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        raster = gdal.Open(str(result.output))
        self.assertEqual(raster.GetGeoTransform(), (80347.5, 5, 0, 236647.5, 0, -5))
        band = raster.GetRasterBand(1)
        self.assertEqual(band.GetUnitType(), "m")
        values = band.ReadAsArray()
        self.assertEqual(int((values == 600).sum()), 231)
        self.assertEqual(int((values == band.GetNoDataValue()).sum()), 25)
        del band, raster
        provenance = json.loads(result.output.with_name("source.json").read_text("utf-8"))
        self.assertEqual(provenance["elevation_datum"], "EPSG:5778")
        self.assertEqual(provenance["attribution"], TERRAIN.attribution)
        self.assertEqual(len(self.project.layerTreeRoot().findGroup("PlotScout").children()), 1)

        self.server.status = 503
        repeat = self.run_job()
        self.assertEqual(repeat[-1].stage, RunStage.COMPLETE)
        self.assertTrue(repeat[-1].from_cache)
        self.assertFalse(any(status.stage == RunStage.DOWNLOAD for status in repeat))
        self.assertNotEqual(result.output, repeat[-1].output)
        self.assertEqual(len(self.server.requests), 1)
        cached = self.cache.lookup(terrain_query(self.request, self.endpoint).url)
        os.utime(cached, (0, time() - MAX_AGE_SECONDS - 1))
        self.assertEqual(self.run_job()[-1].error, RunErrorCode.SERVICE_RESPONSE)
        self.assertTrue(result.output.is_file())

        project_file = self.root / "result.qgz"
        self.assertTrue(self.project.write(str(project_file)))
        self.project.clear()
        self.assertTrue(self.project.read(str(project_file)))
        layers = self.project.mapLayers().values()
        self.assertEqual(len(layers), 2)
        self.assertTrue(all(layer.isValid() for layer in layers))

    def test_partial_and_empty_coverage_are_distinct(self):
        values = np.full((18, 18), 600, dtype=np.float32)
        values[:, :9] = 0
        self.server.payload = self.fixture(values)
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.PARTIAL, result)
        provenance = json.loads(result.output.with_name("source.json").read_text("utf-8"))
        self.assertEqual(provenance["coverage"], "partial")
        self.assertEqual(provenance["valid_cells"], 118)
        self.assertIsNone(self.cache.lookup(terrain_query(self.request, self.endpoint).url))

        self.server.payload = self.fixture(np.zeros((18, 18), dtype=np.float32))
        self.assertEqual(self.run_job()[-1].error, RunErrorCode.NO_COVERAGE)
        self.assertEqual(len(self.project.mapLayers()), 1)

    def test_derivatives_use_unmasked_neighbors_and_publish(self):
        plane = np.tile(600 + np.arange(18, dtype=np.float32) * 2.5, (18, 1))
        self.server.payload = self.fixture(plane)
        self.request = replace(
            self.request, analyses=tuple(TerrainAnalysis), contour_interval_m=5,
        )
        updates = self.run_job()
        result = updates[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        self.assertTrue(any(update.stage == RunStage.ANALYZE for update in updates))
        folder = result.output.parent
        layers = tuple(self.project.mapLayers().values())
        self.assertEqual(len(layers), 4)
        contour = next(layer for layer in layers if layer.providerType() == "ogr")
        self.assertGreater(contour.featureCount(), 0)
        self.assertIn("elevation_m", contour.fields().names())
        hole = QgsGeometry.fromWkt(
            "POLYGON ((80372.5 236592.5, 80397.5 236592.5, 80397.5 236617.5, "
            "80372.5 236617.5, 80372.5 236592.5))"
        )
        features = contour.getFeatures()
        try:
            for feature in features:
                overlap = feature.geometry().intersection(hole)
                self.assertAlmostEqual(overlap.length(), 0)
        finally:
            features.close()

        with gdal.Open(str(folder / "slope.tif")) as slope, gdal.Open(
            str(folder / "aspect.tif")
        ) as aspect:
            degrees = slope.ReadAsArray()
            direction = aspect.ReadAsArray()
            self.assertAlmostEqual(float(degrees[0, 0]), 26.565, places=2)
            self.assertAlmostEqual(float(direction[0, 0]), 270)
            self.assertTrue(np.isnan(degrees[7, 7]))
            self.assertTrue(np.isnan(direction[7, 7]))

        self.assert_files_carry_credit(folder)
        for name in ("slope.tif", "aspect.tif"):
            with gdal.Open(str(folder / name)) as raster:
                self.assertEqual(raster.GetMetadataItem("ATTRIBUTION"), TERRAIN.attribution)
                self.assertEqual(raster.GetMetadataItem("LICENSE"), TERRAIN.license_url)
                self.assertIn(name.removesuffix(".tif"), raster.GetMetadataItem("MODIFICATION"))
        provenance = json.loads((folder / "source.json").read_text("utf-8"))
        analyses = provenance["analyses"]
        self.assertEqual(set(analyses), {kind.value for kind in TerrainAnalysis})
        self.assertEqual(analyses["slope"]["coverage"]["valid_cells"], 231)
        self.assertEqual(float(analyses["contours"]["parameters"]["interval_m"]), 5)

        self.server.status = 503
        cached = self.run_job()[-1]
        self.assertTrue(cached.from_cache)
        self.assertTrue(cached.output.with_name("aspect.tif").is_file())
        self.assertEqual(len(self.server.requests), 1)

    def test_invalid_payload_cancellation_and_retry(self):
        self.server.payload = b"<ExceptionReport>no data</ExceptionReport>"
        self.assertEqual(self.run_job()[-1].error, RunErrorCode.INVALID_RASTER)
        self.server.status = None
        updates = self.run_job(on_download=self.controller.cancel)
        self.assertEqual(updates[-1].stage, RunStage.CANCELED)
        self.assertFalse(self.request.output_directory.exists())
        self.assertFalse(self.cache.directory.exists())

        self.server.status = 200
        self.server.payload = self.fixture(np.full((18, 18), 600, dtype=np.float32))
        self.assertEqual(self.run_job()[-1].stage, RunStage.COMPLETE)

    def test_dxf_carries_heights_for_contours_buildings_and_roads(self):
        self.request = replace(
            self.request, dataset_ids=(TERRAIN.dataset_id, BUILDINGS.dataset_id, ROADS.dataset_id),
            analyses=(TerrainAnalysis.CONTOURS,), contour_interval_m=5, dxf=True,
        )
        # A plane rising 1 m every 2 m eastwards: z = 600 + (x - 80345) / 2.
        terrain = self.fixture(np.tile(600 + np.arange(18, dtype=np.float32) * 2.5, (18, 1)))
        extracts = self.extract_fixture({
            BUILDINGS.dataset_id: [self.feature(
                "POLYGON ((80357.5 236577.5, 80367.5 236577.5, 80367.5 236587.5, "
                "80357.5 236587.5, 80357.5 236577.5))", 1, {},
            )],
            ROADS.dataset_id: [self.feature(
                "LINESTRING (80337.5 236627.5, 80437.5 236627.5)", 2, {"OBJEKT": "S-1"}
            )],
        })
        self.server.payload = lambda path: (
            terrain if path.startswith("/terrain") else extracts(path)
        )
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        folder = result.output.parent
        lines = {}
        with gdal.OpenEx(str(folder / "site.dxf"), gdal.OF_VECTOR) as drawing:
            for feature in drawing.GetLayer(0):
                geometry = feature.GetGeometryRef()
                points = [geometry.GetPoint(i) for i in range(geometry.GetPointCount())]
                lines.setdefault(feature.GetField("Layer"), []).append(points)
                if feature.GetField("Layer") == "QUELLE":
                    credit = feature.GetField("Text")
        self.assertEqual(set(lines), {"HOEHENLINIEN", "GEBAEUDE", "STRASSEN", "QUELLE"})
        for line in lines["HOEHENLINIEN"]:
            for x, _y, z in line:
                self.assertEqual(z % 5, 0)
                self.assertAlmostEqual(z, 600 + (x - 80345) / 2, places=3)
        for x, _y, z in lines["GEBAEUDE"][0]:
            self.assertAlmostEqual(z, 606.25, places=2)
        road = lines["STRASSEN"][0]
        self.assertGreater(len(road), 10)
        for x, _y, z in road:
            self.assertAlmostEqual(z, 600 + (x - 80345) / 2, places=2)
        provenance = json.loads((folder / "source.json").read_text("utf-8"))
        self.assertEqual(provenance["dxf"]["entities"]["GEBAEUDE"], 1)
        self.assertEqual(credit.replace("\xa0", " "), TERRAIN.attribution)
        header = (folder / "site.dxf").read_text("cp1252").split()
        self.assertEqual(header[header.index("$INSUNITS") + 2], "6")
        self.assertFalse((folder / "terrain-source.tif").exists())

    def test_dxf_without_terrain_is_flat_and_needs_a_vector_source(self):
        self.request = replace(self.request, dataset_ids=(ORTHOPHOTO.dataset_id,), dxf=True)
        self.assertEqual(self.run_job()[-1].error, RunErrorCode.DEPENDENCY)
        self.request = replace(self.request, dataset_ids=(BUILDINGS.dataset_id,))
        self.server.payload = self.extract_fixture({BUILDINGS.dataset_id: [self.feature(
            "POLYGON ((80357.5 236577.5, 80367.5 236577.5, 80367.5 236587.5, "
            "80357.5 236577.5))", 1, {},
        )]})
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        with gdal.OpenEx(str(result.output.with_name("site.dxf")), gdal.OF_VECTOR) as drawing:
            heights = {
                feature.GetGeometryRef().GetZ() for feature in drawing.GetLayer(0)
            }
        self.assertEqual(heights, {0.0})

    def test_building_heights_surface_mesh_and_roof_outlines(self):
        self.request = replace(
            self.request,
            dataset_ids=(TERRAIN.dataset_id, SURFACE.dataset_id, BUILDINGS.dataset_id),
            terrain_resolution_m=1.0, building_heights=True, mesh_formats=("obj", "stl"),
            dxf=True,
        )
        query = terrain_query(self.request)
        shape = (query.height, query.width)
        terrain = self.fixture(np.full(shape, 600, dtype=np.float32))
        surface = self.fixture(np.full(shape, 608, dtype=np.float32))
        extracts = self.extract_fixture({BUILDINGS.dataset_id: [self.feature(
            "POLYGON ((80357.5 236577.5, 80367.5 236577.5, 80367.5 236587.5, "
            "80357.5 236587.5, 80357.5 236577.5))", 1, {},
        )]})

        def payload(path):
            if path.startswith("/terrain"):
                return terrain
            return surface if path.startswith("/tiris-dsm") else extracts(path)

        self.server.payload = payload
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        folder = result.output.parent
        layer = QgsVectorLayer(f"{folder / 'buildings.gpkg'}|layername=buildings", "b", "ogr")
        if not layer.isValid():
            layer = QgsVectorLayer(str(folder / "buildings.gpkg"), "b", "ogr")
        feature = next(layer.getFeatures())
        self.assertEqual(
            (feature["ground_m"], feature["height_m"], feature["height_max_m"]), (600, 8, 8)
        )
        del layer
        with gdal.Open(str(folder / "surface.tif")) as raster:
            self.assertEqual(float(raster.ReadAsArray().max()), 608)
        stl = (folder / "terrain.stl").read_bytes()
        count = int.from_bytes(stl[80:84], "little")
        self.assertEqual(len(stl), 84 + 50 * count)
        lines = (folder / "terrain.obj").read_text("ascii").splitlines()
        vertices = [list(map(float, line.split()[1:])) for line in lines if line.startswith("v ")]
        faces = [[int(v) - 1 for v in line.split()[1:]] for line in lines if line.startswith("f ")]
        self.assertEqual(len(faces), count)
        for face in faces[:20]:
            a, b, c = np.array([vertices[index] for index in face])
            self.assertGreater(np.cross(b - a, c - a)[2], 0)
        with gdal.OpenEx(str(folder / "site.dxf"), gdal.OF_VECTOR) as drawing:
            roof = [
                item.GetGeometryRef().GetZ() for item in drawing.GetLayer(0)
                if item.GetField("Layer") == "GEBAEUDE_DACH"
            ]
        self.assertEqual(roof, [608])
        provenance = json.loads((folder / "source.json").read_text("utf-8"))
        self.assertEqual(provenance["mesh"]["triangles"], count)
        self.assertEqual(provenance["datasets"][BUILDINGS.dataset_id]["heights"]["measured"], 1)
        self.assertEqual(provenance["datasets"][SURFACE.dataset_id]["source_coverage"], "8")

    def test_planning_layers_keep_whole_parcels_and_export_a_plan(self):
        self.request = replace(
            self.request,
            dataset_ids=(PARCELS.dataset_id, ZONING.dataset_id, FLOOD_ZONES.dataset_id),
            dxf=True, plan_paper="A4",
        )
        # The square reaches far beyond the area on the western side.
        wide = (
            "POLYGON ((80300 236580, 80370 236580, 80370 236590, 80300 236590, "
            "80300 236580))"
        )
        self.server.payload = self.extract_fixture({
            PARCELS.dataset_id: [self.feature(wide, 1, {"GNR": "12/3"})],
            ZONING.dataset_id: [self.feature(wide, 1, {"OBJEKT": "BW", "BESCHTXT": "W"})],
            FLOOD_ZONES.dataset_id: [],
        })
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        folder = result.output.parent

        def extent(name):
            layer = QgsVectorLayer(str(folder / f"{name}.gpkg"), name, "ogr")
            return layer.featureCount(), layer.extent().xMinimum()

        count, west = extent("parcels")
        self.assertEqual(count, 1)
        self.assertAlmostEqual(west, 80300, delta=0.01)
        count, west = extent("zoning")
        self.assertEqual(count, 1)
        self.assertAlmostEqual(west, self.request.study_area.bounds[0], delta=0.01)
        self.assertEqual(extent("flood_zones")[0], 0)
        self.assertEqual((folder / "plan.pdf").read_bytes()[:4], b"%PDF")
        with gdal.OpenEx(str(folder / "site.dxf"), gdal.OF_VECTOR) as drawing:
            layers = {item.GetField("Layer") for item in drawing.GetLayer(0)}
        self.assertEqual(layers, {"GRUNDSTUECKE", "WIDMUNG", "QUELLE"})
        provenance = json.loads((folder / "source.json").read_text("utf-8"))
        self.assertIn("BEV", provenance["datasets"][PARCELS.dataset_id]["attribution"])

    def test_heights_and_mesh_preconditions(self):
        both = (TERRAIN.dataset_id, SURFACE.dataset_id, BUILDINGS.dataset_id)
        for changes, code in (
            ({"building_heights": True}, RunErrorCode.DEPENDENCY),
            ({"building_heights": True, "dataset_ids": both}, RunErrorCode.HEIGHT_RESOLUTION),
            ({"mesh_formats": ("obj",), "dataset_ids": (BUILDINGS.dataset_id,)},
             RunErrorCode.DEPENDENCY),
        ):
            self.request, before = replace(self.request, **changes), self.request
            self.assertEqual(self.run_job()[-1].error, code, changes)
            self.request = before
        large = replace(self.request.study_area, bounds=(80350, 236570, 81450, 237670))
        self.request = replace(
            self.request, study_area=large, mesh_formats=("stl",), terrain_resolution_m=1.0
        )
        self.assertEqual(self.run_job()[-1].error, RunErrorCode.MESH_LIMIT)
        self.assertFalse(self.server.requests)

    def test_buildings_roads_photo_figure_ground_cache_and_reopen(self):
        self.request = replace(
            self.request, dataset_ids=(BUILDINGS.dataset_id, ROADS.dataset_id, ORTHOPHOTO.dataset_id),
            figure_ground=True,
        )
        building = self.feature(
            "MULTIPOLYGON (((80337.5 236577.5, 80367.5 236577.5, 80367.5 236587.5, "
            "80337.5 236587.5, 80337.5 236577.5)), ((80387.5 236607.5, 80407.5 236607.5, "
            "80407.5 236637.5, 80387.5 236637.5, 80387.5 236607.5)))",
            1, {"CATEGORY": "test outline"},
        )
        roads = self.feature(
            "LINESTRING (80337.5 236627.5, 80437.5 236627.5)", 2, {"OBJEKT": "S-123"}
        )
        photo = self.photo_fixture()
        self.server.payload = self.extract_fixture(
            {BUILDINGS.dataset_id: [building], ROADS.dataset_id: [roads]}, photo=photo
        )

        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        self.assertTrue(result.coverage_unknown)
        directory = result.output.parent
        self.assert_files_carry_credit(directory)
        self.assertEqual({path.name for path in directory.iterdir()}, {
            "buildings.gpkg", "roads.gpkg", "orthophoto.tif", "schwarzplan.gpkg", "source.json",
        })
        provenance = json.loads((directory / "source.json").read_text("utf-8"))["datasets"]
        self.assertEqual(provenance[ORTHOPHOTO.dataset_id]["resolution_m"], 0.5)
        self.assertEqual(provenance[ROADS.dataset_id]["source_filter"], "OBJEKT LIKE 'S-%'")
        self.assertEqual(provenance[BUILDINGS.dataset_id]["coverage"], "unknown")
        for spec in (BUILDINGS, ROADS, ORTHOPHOTO):
            self.assertEqual(provenance[spec.dataset_id]["attribution"], spec.attribution)
            self.assertEqual(provenance[spec.dataset_id]["license"], spec.license_url)
        with gdal.Open(str(directory / "orthophoto.tif")) as raster:
            alpha = raster.GetRasterBand(4)
            self.assertEqual(alpha.GetColorInterpretation(), gdal.GCI_AlphaBand)
            self.assertEqual(int((alpha.ReadAsArray() == 0).sum()), 2500)

        result_project = self.root / "design.qgz"
        self.assertTrue(self.project.write(str(result_project)))
        self._clear_project()
        self.assertTrue(self.project.read(str(result_project)))
        layers = {
            Path(layer.source().split("|")[0]).stem: layer
            for layer in self.project.mapLayers().values()
        }
        self.assertEqual(set(layers), {"buildings", "roads", "orthophoto", "schwarzplan"})
        self.assertTrue(all(layer.isValid() and layer.crs().authid() == "EPSG:31254"
                            for layer in layers.values()))
        self.assertEqual(layers["schwarzplan"].renderer().symbol().color().name(), "#000000")
        self.assertEqual(layers["buildings"].metadata().rights(), [BUILDINGS.attribution])
        self.assertIn("CATEGORY", layers["buildings"].fields().names())
        self.assertTrue(layers["buildings"].startEditing())
        feature_id = next(layers["buildings"].getFeatures()).id()
        field = layers["buildings"].fields().indexFromName("CATEGORY")
        self.assertTrue(layers["buildings"].changeAttributeValue(feature_id, field, "edited"))
        self.assertTrue(layers["buildings"].commitChanges())
        self.assertEqual(layers["buildings"].getFeature(feature_id)["CATEGORY"], "edited")
        self.assertAlmostEqual(layers["schwarzplan"].getFeature(feature_id).geometry().area(),
                               700, places=2)
        self.assertAlmostEqual(next(layers["roads"].getFeatures()).geometry().length(), 80, places=2)
        self.assertEqual(len(self.server.requests), 5)

        self.server.status = 503
        repeat = self.run_job()
        self.assertEqual(repeat[-1].stage, RunStage.COMPLETE, repeat[-1])
        self.assertTrue(repeat[-1].from_cache)
        self.assertEqual(len(self.server.requests), 5)

    def test_empty_buildings_and_figure_ground_are_valid_project_layers(self):
        self.request = replace(
            self.request, dataset_ids=(BUILDINGS.dataset_id,), figure_ground=True,
        )
        self.server.payload = self.extract_fixture({BUILDINGS.dataset_id: []})
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        layers = tuple(self.project.mapLayers().values())
        self.assertEqual(len(layers), 2)
        self.assertTrue(all(layer.isValid() and layer.featureCount() == 0 for layer in layers))
        self.assertEqual(len(self.server.requests), 1)

    def test_incomplete_feature_page_discards_staged_run_and_retry_succeeds(self):
        self.request = replace(self.request, dataset_ids=(ORTHOPHOTO.dataset_id, BUILDINGS.dataset_id))
        polygon = "POLYGON ((80347.5 236567.5, 80349.5 236567.5, 80349.5 236569.5, 80347.5 236567.5))"
        example = self.feature(polygon, 1, {})
        features = [
            replace_feature_id(example, identifier)
            for identifier in range(1, FEATURE_PAGE_SIZE + 2)
        ]
        photo = self.photo_fixture()
        payload = self.extract_fixture({BUILDINGS.dataset_id: features}, photo=photo)

        def missing_page(path):
            document = payload(path)
            if f"objectIds={FEATURE_PAGE_SIZE + 1}" in path:
                return b'{"type":"FeatureCollection","features":[]}'
            return document

        self.server.payload = missing_page
        self.assertEqual(self.run_job()[-1].error, RunErrorCode.INVALID_FEATURES)
        self.assertFalse(self.request.output_directory.exists())
        self.assertFalse(self.project.mapLayers())
        self.server.payload = payload
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        self.assertEqual(sum("objectIds=" in path for path in self.server.requests), 4)

    def test_photo_limits_and_partial_coverage(self):
        self.request = replace(self.request, dataset_ids=(ORTHOPHOTO.dataset_id,))
        self.server.payload = self.photo_fixture(black=True)
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.PARTIAL, result)
        with gdal.Open(str(result.output)) as raster:
            alpha = raster.GetRasterBand(4).ReadAsArray()
            self.assertEqual(int(alpha[0, 0]), 0)
            self.assertEqual(int(alpha[0, 1]), 255)
        self.assertFalse(self.cache.directory.exists())

        large = replace(self.request.study_area, bounds=(80347.5, 236567.5, 82350, 238570))
        self.request = replace(self.request, study_area=large, orthophoto_resolution_m=0.2)
        self.assertEqual(self.run_job()[-1].error, RunErrorCode.ORTHOPHOTO_LIMIT)
        self.assertEqual(len(self.server.requests), 1)

    def feature(self, wkt, identifier, attributes):
        transform = QgsCoordinateTransform(
            QgsCoordinateReferenceSystem("EPSG:31254"),
            QgsCoordinateReferenceSystem("EPSG:4326"), self.project.transformContext(),
        )
        geometry = QgsGeometry.fromWkt(wkt)
        geometry.transform(transform)
        return {
            "type": "Feature", "geometry": json.loads(geometry.asJson(12)),
            "properties": {"OBJECTID": identifier, **attributes},
        }

    def photo_fixture(self, *, black=False):
        query = orthophoto_query(self.request)
        path = self.root / "photo.tif"
        with gdal.GetDriverByName("GTiff").Create(
            str(path), query.width, query.height, 3, gdal.GDT_Byte,
        ) as raster:
            spatial = osr.SpatialReference()
            spatial.ImportFromEPSG(31254)
            raster.SetSpatialRef(spatial)
            step = query.resolution_m
            raster.SetGeoTransform((query.bounds[0], step, 0, query.bounds[3], 0, -step))
            for band in range(1, 4):
                pixels = np.full((query.height, query.width), band * 35, dtype=np.uint8)
                if black:
                    pixels[0, 0] = 0
                raster.GetRasterBand(band).WriteArray(pixels)
        return path.read_bytes()

    def extract_fixture(self, extracts, *, photo=None):
        def payload(path):
            url = urlsplit(path)
            if url.path[1:] == ORTHOPHOTO.dataset_id:
                return photo
            params = parse_qs(url.query)
            features = extracts[url.path[1:]]
            if url.path[1:] == ROADS.dataset_id:
                self.assertEqual(params["where"], ["OBJEKT LIKE 'S-%'"])
            if "returnIdsOnly" in params:
                body = {"objectIdFieldName": "OBJECTID",
                        "objectIds": [feature["properties"]["OBJECTID"] for feature in features]}
            else:
                ids = {int(value) for value in params["objectIds"][0].split(",")}
                body = {"type": "FeatureCollection", "features": [
                    feature for feature in features if feature["properties"]["OBJECTID"] in ids
                ]}
            return json.dumps(body).encode("utf-8")
        return payload

    def test_project_clear_cancels_the_active_download(self):
        self.server.status = None
        updates = self.run_job(on_download=self.project.clear)
        self.assertEqual(updates[-1].stage, RunStage.CANCELED)
        self.assertTrue(any(status.stage == RunStage.CANCELING for status in updates))
        self.assertFalse(self.request.output_directory.exists())
        self.assertFalse(self.project.mapLayers())

    def test_transfer_limit_and_timeout(self):
        def download(filename):
            loop = QEventLoop()
            errors = []
            transfer = Download(
                self.endpoint, self.root / filename, self.project,
                timeout_ms=300, max_bytes=20,
            )
            transfer.finished.connect(errors.append)
            transfer.finished.connect(lambda _error: loop.quit())
            transfer.start()
            if not errors:
                QTimer.singleShot(4000, loop.quit)
                loop.exec()
            transfer.deleteLater()
            return errors

        self.server.payload = b"a" * 100
        self.assertEqual(download("large"), [RunErrorCode.TRANSFER_LIMIT])
        self.server.status = None
        self.assertEqual(download("slow"), [RunErrorCode.TIMEOUT])


def replace_feature_id(feature, identifier):
    return {**feature, "properties": {**feature["properties"], "OBJECTID": identifier}}

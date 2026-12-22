# SPDX-License-Identifier: GPL-3.0-or-later
"""Download, publish and find the inputs of the sun calculation, over loopback."""

import json
import unittest
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

try:
    import qgis.core
except ModuleNotFoundError as error:
    if error.name != "qgis":
        raise
    raise unittest.SkipTest("QGIS Python is required for workflow tests") from error

import numpy as np
from osgeo import gdal, osr

from plotscout.contracts import RunError, RunErrorCode, RunStage
from plotscout.outputs.site_layers import find_sun_data
from plotscout.providers.tirol import (
    COVERAGE_BOUNDS, HORIZON, SUN_DATASETS, SUN_SURFACE, SUN_TERRAIN, horizon_query, sun_query,
)
from plotscout.workflow.run import ROLE_PROPERTY
from plotscout.workflow.site import load_site
from tests.workflow import test_terrain

SUN_IDS = tuple(spec.dataset_id for spec in SUN_DATASETS)


class SunDataTest(unittest.TestCase):
    """Uses the loopback server of the terrain tests."""

    setUpClass = test_terrain.TirisWorkflowTest.__dict__["setUpClass"]
    setUp = test_terrain.TirisWorkflowTest.setUp
    _clear_project = test_terrain.TirisWorkflowTest._clear_project
    run_job = test_terrain.TirisWorkflowTest.run_job

    def grid_payload(self, value=600.0):
        """Answer each WCS request with a flat grid of the requested shape."""
        def payload(path):
            params = parse_qs(urlsplit(path).query)
            left, bottom, right, top = map(float, params["BBOX"][0].split(","))
            width, height = int(params["WIDTH"][0]), int(params["HEIGHT"][0])
            target = self.root / "payload.tif"
            spatial = osr.SpatialReference()
            spatial.ImportFromEPSG(31254)
            with gdal.GetDriverByName("GTiff").Create(
                str(target), width, height, 1, gdal.GDT_Float32
            ) as raster:
                raster.SetSpatialRef(spatial)
                raster.SetGeoTransform(
                    (left, (right - left) / width, 0, top, 0, -(top - bottom) / height)
                )
                raster.GetRasterBand(1).WriteArray(
                    np.full((height, width), value, dtype=np.float32)
                )
            return target.read_bytes()
        return payload

    def test_queries_cover_the_surroundings_and_the_mountains(self):
        request = replace(self.request, dataset_ids=SUN_IDS)
        xmin, ymin, xmax, ymax = request.study_area.bounds
        for surface, coverage in ((False, "7"), (True, "8")):
            query = sun_query(request, "https://example.test/wcs", surface=surface)
            self.assertEqual(query.coverage, coverage)
            self.assertEqual(query.resolution_m, 1.0)
            self.assertLessEqual(query.bounds[0], xmin - 200)
            self.assertGreaterEqual(query.bounds[2], xmax + 200)
            self.assertLess(query.width * query.height, 300_000)
        far = horizon_query(request)
        self.assertEqual((far.resolution_m, far.coverage, far.width, far.height),
                         (20.0, "1", 1000, 1000))
        self.assertLessEqual(far.bounds[0], xmin - 9_900)
        self.assertGreaterEqual(far.bounds[3], ymax + 9_900)

    def test_horizon_is_cut_at_the_coverage_and_refused_outside_it(self):
        west = COVERAGE_BOUNDS[0]
        area = replace(self.request.study_area, bounds=(west + 500, 236600, west + 560, 236660))
        far = horizon_query(replace(self.request, study_area=area, dataset_ids=SUN_IDS))
        self.assertGreaterEqual(far.bounds[0], west)
        self.assertEqual(far.width, round((far.bounds[2] - far.bounds[0]) / 20))
        outside = replace(self.request.study_area, bounds=(west - 500, 236600, west - 440, 236660))
        with self.assertRaises(RunError) as caught:
            horizon_query(replace(self.request, study_area=outside, dataset_ids=SUN_IDS))
        self.assertEqual(caught.exception.code, RunErrorCode.NO_COVERAGE)

    def test_a_too_large_area_is_refused_before_any_download(self):
        area = replace(self.request.study_area, bounds=(80000, 236000, 82000, 238000))
        request = replace(self.request, study_area=area, dataset_ids=SUN_IDS)
        with self.assertRaises(RunError) as caught:
            sun_query(request)
        self.assertEqual(caught.exception.code, RunErrorCode.REQUEST_LIMIT)
        # A coarser grid fits.
        sun_query(replace(request, sun_resolution_m=2.0))
        with self.assertRaises(RunError) as caught:
            sun_query(replace(request, sun_resolution_m=3.0))
        self.assertEqual(caught.exception.code, RunErrorCode.INVALID_REQUEST)

    def test_sun_data_is_written_whole_loaded_hidden_and_found(self):
        self.request = replace(self.request, dataset_ids=SUN_IDS)
        self.assertIsNone(find_sun_data(self.project))
        self.server.payload = self.grid_payload()
        result = self.run_job()[-1]
        self.assertEqual(result.stage, RunStage.COMPLETE, result)
        self.assertTrue(result.coverage_unknown is False)
        folder = result.output.parent
        with gdal.Open(str(folder / "sun_terrain.tif")) as raster:
            values = raster.ReadAsArray()
            # The polygon has a hole and the surroundings lie outside: both are kept.
            self.assertTrue((values == 600).all())
            self.assertGreater(raster.RasterXSize, 480)
        data = find_sun_data(self.project)
        self.assertEqual(data.directory, folder)
        self.assertIsNotNone(data.horizon)
        self.assertEqual(load_site(data).horizon.angle(180), 0)
        group = self.project.layerTreeRoot().findGroup("PlotScout")
        roles = {
            node.layer().customProperty(ROLE_PROPERTY): node.itemVisibilityChecked()
            for node in group.findLayers()
        }
        self.assertEqual(roles, {"sun_terrain": False, "sun_surface": False, "horizon": False})
        datasets = json.loads((folder / "source.json").read_text("utf-8"))["datasets"]
        self.assertEqual(set(datasets), {SUN_TERRAIN.dataset_id, SUN_SURFACE.dataset_id,
                                         HORIZON.dataset_id})

    def test_an_empty_service_answer_is_reported_and_nothing_is_published(self):
        self.request = replace(self.request, dataset_ids=SUN_IDS)
        self.server.payload = self.grid_payload(0.0)
        result = self.run_job()[-1]
        self.assertEqual((result.stage, result.error), (RunStage.FAILED, RunErrorCode.NO_COVERAGE))
        self.assertFalse(self.project.mapLayers())
        self.assertFalse(self.request.output_directory.exists())


if __name__ == "__main__":
    unittest.main()

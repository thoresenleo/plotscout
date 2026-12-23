# SPDX-License-Identifier: GPL-3.0-or-later
"""Run inside QGIS Desktop using --code."""

import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from time import perf_counter, sleep

import numpy as np
import qgis.utils
from osgeo import gdal, osr
from pyplugin_installer import instance
from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsMapRendererCustomPainterJob,
    QgsMapSettings,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.gui import QgsFileWidget, QgsMapLayerComboBox
from qgis.PyQt.QtCore import (
    QCoreApplication, QEvent, QEventLoop, QPoint, QSize, QTimer, Qt, QVariant,
)
from qgis.PyQt.QtGui import QColor, QImage, QPainter
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QAction, QCheckBox, QComboBox, QDockWidget, QDoubleSpinBox, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSpinBox, QToolButton, QWidget,
)


class ControlledResponse(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.server.fail:
            self.send_error(503)
        else:
            self.server.waiting.set()
            self.server.release.wait(5)

    def log_message(self, *_args):
        pass


def verify_datasets(dock: QDockWidget, live: bool) -> str:
    from plotscout.contracts import RunErrorCode, RunStage
    from plotscout.providers.tirol import DATASETS, SUN_DATASETS, TERRAIN

    german = os.environ["PLOTSCOUT_TEST_LANGUAGE"] == "de"
    credit = dock.findChild(QLabel, "PlotScoutDataCredit")
    assert credit.openExternalLinks()
    assert "creativecommons.org" in credit.text()
    assert "tirol.gv.at/data/nutzungsbedingungen" in credit.text()
    check = dock.findChild(QCheckBox, "PlotScoutTerrainDataset")
    folder = dock.findChild(QgsFileWidget, "PlotScoutOutputDirectory")
    action = dock.findChild(QPushButton, "PlotScoutRunAction")
    assert check is not None and folder is not None and action is not None
    status_text = dock.findChild(QLabel, "PlotScoutRunStatus")
    assert status_text is not None
    assert not check.isChecked()
    assert not action.isEnabled()
    reports = Path(os.environ["PLOTSCOUT_TEST_REPORT"]).parent
    output_folder = reports / f"outputs-{os.environ['PLOTSCOUT_TEST_LANGUAGE']}"
    folder.setFilePath(str(output_folder))
    assert not action.isEnabled(), "Downloads require explicit opt-in"
    check.setChecked(True)
    assert action.isEnabled(), status_text.text()
    buildings = dock.findChild(QCheckBox, "PlotScoutBuildingsDataset")
    roads = dock.findChild(QCheckBox, "PlotScoutRoadsDataset")
    photo = dock.findChild(QCheckBox, "PlotScoutOrthophotoDataset")
    figure = dock.findChild(QCheckBox, "PlotScoutFigureGround")
    resolution = dock.findChild(QComboBox, "PlotScoutOrthophotoResolution")
    assert buildings and roads and photo and figure and resolution
    assert not figure.isChecked() and resolution.isHidden()
    figure.setChecked(True)
    assert not action.isEnabled(), "Figure-ground requires opt-in to buildings"
    for dataset in (buildings, roads, photo):
        assert not dataset.isChecked()
        dataset.setChecked(True)
    assert action.isEnabled() and not resolution.isHidden()
    for kind in ("contours", "slope", "aspect"):
        analysis = dock.findChild(QCheckBox, f"PlotScoutAnalysis_{kind}")
        assert analysis is not None and not analysis.isChecked(), kind
        analysis.setChecked(True)
    dock.findChild(QDoubleSpinBox, "PlotScoutContourInterval").setValue(2)
    dock.findChild(QCheckBox, "PlotScoutDxf").setChecked(True)
    terrain_resolution = dock.findChild(QComboBox, "PlotScoutTerrainResolution")
    terrain_resolution.setCurrentIndex(terrain_resolution.findData(1.0))
    dock.findChild(QCheckBox, "PlotScoutSurfaceDataset").setChecked(True)
    for name in ("Parcels", "Zoning", "FloodZones", "FloodAreas"):
        dock.findChild(QCheckBox, f"PlotScout{name}Dataset").setChecked(True)
    plan = dock.findChild(QComboBox, "PlotScoutPlan")
    plan.setCurrentIndex(plan.findData("A4"))
    for name in ("PlotScoutBuildingHeights", "PlotScoutMesh_obj", "PlotScoutMesh_stl"):
        dock.findChild(QCheckBox, name).setChecked(True)
    project = QgsProject.instance()
    controller = qgis.utils.plugins["plotscout"].controller
    stages = []

    def run_once(expected, *, on_tick=None) -> float:
        stages.clear()
        assert action.isEnabled(), (
            status_text.text(), dock.study_area, check.isChecked(), folder.filePath()
        )
        loop = QEventLoop()
        deadline = QTimer()
        deadline.setSingleShot(True)
        deadline.timeout.connect(loop.quit)
        poll = QTimer()
        if on_tick is not None:
            poll.timeout.connect(on_tick)
        terminal = (RunStage.COMPLETE, RunStage.PARTIAL, RunStage.FAILED, RunStage.CANCELED)

        def capture(status):
            stages.append(status)
            if status.stage in terminal:
                loop.quit()

        controller.status_changed.connect(capture)
        started = perf_counter()
        try:
            QTest.keyClick(action, Qt.Key.Key_Space)
            if not stages or stages[-1].stage not in terminal:
                deadline.start(55_000)
                if on_tick is not None:
                    poll.start(20)
                loop.exec()
        finally:
            poll.stop()
            controller.status_changed.disconnect(capture)
        assert stages and stages[-1].stage == expected, (stages, status_text.text())
        assert action.isEnabled() and check.isEnabled(), "Run controls did not reset"
        return perf_counter() - started

    with ThreadingHTTPServer(("127.0.0.1", 0), ControlledResponse) as server:
        server.fail = False
        server.waiting, server.release = Event(), Event()
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        worker.start()
        endpoint = f"http://127.0.0.1:{server.server_port}/terrain"
        controller._endpoints[TERRAIN.dataset_id] = endpoint
        observed_busy = []

        def cancel_on_transfer():
            if server.waiting.is_set() and stages[-1].stage == RunStage.DOWNLOAD:
                observed_busy.append((action.text(), check.isEnabled()))
                QTest.keyClick(action, Qt.Key.Key_Space)

        try:
            run_once(RunStage.CANCELED, on_tick=cancel_on_transfer)
            assert observed_busy == [("&Abbrechen" if german else "&Cancel", False)]
            assert any(status.stage == RunStage.CANCELING for status in stages)
            assert status_text.text() == (
                "Verarbeitung abgebrochen." if german else "Run canceled."
            )
            server.release.set()
            server.fail = True
            run_once(RunStage.FAILED)
            assert stages[-1].error == RunErrorCode.SERVICE_RESPONSE
            assert ("Anfrage abgelehnt" if german else "rejected the request") in status_text.text()
            assert not project.mapLayers(), "A failed run published layers"
            assert not output_folder.exists(), "A failed run left output on disk"
        finally:
            controller._endpoints.pop(TERRAIN.dataset_id)
            server.release.set()
            server.shutdown()
            worker.join()
    if not live:
        return "loopback cancellation and service error"

    first_time = run_once(RunStage.COMPLETE)
    first = stages[-1].output
    assert any(status.stage == RunStage.DOWNLOAD for status in stages)
    assert any(status.stage == RunStage.ANALYZE for status in stages)
    assert stages[-1].coverage_unknown
    second_time = run_once(RunStage.COMPLETE)
    second = stages[-1].output
    assert all(status.stage != RunStage.DOWNLOAD for status in stages)
    assert stages[-1].from_cache
    assert first != second
    group = project.layerTreeRoot().findGroup("PlotScout")
    assert group is not None
    layers = {
        Path(node.layer().source().split("|", 1)[0]): node.layer()
        for node in group.findLayers()
    }
    for path in (first, second):
        with gdal.OpenEx(str(path.with_name("site.dxf")), gdal.OF_VECTOR) as drawing:
            names = {feature.GetField("Layer") for feature in drawing.GetLayer(0)}
        assert names == {
            "HOEHENLINIEN", "GEBAEUDE", "GEBAEUDE_DACH", "STRASSEN", "QUELLE",
            "GRUNDSTUECKE", "WIDMUNG",
        }, names
        for name in ("terrain.obj", "terrain.stl", "plan.pdf"):
            assert path.with_name(name).stat().st_size > 1000, name
        buildings_layer = layers[path.with_name("buildings.gpkg")]
        assert any(
            feature["height_m"] and feature["height_m"] > 2
            for feature in buildings_layer.getFeatures()
        ), "No plausible building height"
        datasets = json.loads(path.with_name("source.json").read_text("utf-8"))["datasets"]
        # The sun data is a separate choice and stays off in this run.
        assert set(datasets) == set(DATASETS) - {spec.dataset_id for spec in SUN_DATASETS}
        for identifier, details in datasets.items():
            spec = DATASETS[identifier]
            assert details["attribution"] == spec.attribution
            assert details["license"] == spec.license_url
            assert details["source_cached"] == (path == second)
            for name in details["files"]:
                metadata = layers[path.with_name(name)].metadata()
                assert spec.attribution in metadata.rights()
                assert any(spec.license_url in license for license in metadata.licenses())
        for filename in (
            "terrain.tif", "contours.gpkg", "slope.tif", "aspect.tif",
            "buildings.gpkg", "roads.gpkg", "orthophoto.tif", "schwarzplan.gpkg", "surface.tif",
            "parcels.gpkg", "zoning.gpkg", "flood_zones.gpkg", "flood_areas.gpkg",
        ):
            layer = layers[path.with_name(filename)]
            assert layer.isValid() and layer.crs().authid() == "EPSG:31254", filename
        for filename in ("contours.gpkg", "buildings.gpkg", "roads.gpkg", "schwarzplan.gpkg"):
            assert layers[path.with_name(filename)].featureCount() > 0, filename
        figure_layer = layers[path.with_name("schwarzplan.gpkg")]
        assert figure_layer.renderer().symbol().color().name() == "#000000"
        assert layers[path.with_name("orthophoto.tif")].renderer().alphaBand() == 4
        with gdal.Open(str(path.with_name("orthophoto.tif"))) as raster:
            assert raster.RasterCount == 4
            assert raster.GetRasterBand(4).GetColorInterpretation() == gdal.GCI_AlphaBand
    # A GeoPackage opened on its own keeps the credit; GeoTIFFs carry tags.
    for filename in ("contours.gpkg", "buildings.gpkg", "roads.gpkg", "schwarzplan.gpkg"):
        source = layers[first.with_name(filename)].source()
        standalone = QgsVectorLayer(source, filename, "ogr")
        assert standalone.metadata().rights() == [DATASETS["tiris-buildings"].attribution], filename
        del standalone
    for filename in ("terrain.tif", "slope.tif", "aspect.tif", "orthophoto.tif"):
        with gdal.Open(str(first.with_name(filename))) as raster:
            assert raster.GetMetadataItem("ATTRIBUTION"), filename
    verify_render(layers[first.with_name("schwarzplan.gpkg")], QColor("white"))
    verify_render(layers[first.with_name("orthophoto.tif")], QColor("magenta"))
    building = layers[first.with_name("buildings.gpkg")]
    assert building.startEditing()
    assert building.addAttribute(QgsField("m5_check", QVariant.String))
    with_features = building.getFeatures()
    try:
        feature_id = next(with_features).id()
    finally:
        with_features.close()
    assert building.changeAttributeValue(
        feature_id, building.fields().indexFromName("m5_check"), "saved edit"
    )
    assert building.commitChanges(), building.commitErrors()
    project_file = output_folder / "site-study.qgz"
    assert project.write(str(project_file))
    project.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert project.read(str(project_file))
    reopened = {
        Path(layer.source().split("|", 1)[0]): layer
        for layer in project.mapLayers().values()
    }
    assert reopened.keys() == layers.keys()
    assert all(layer.isValid() for layer in reopened.values())
    assert reopened[first.with_name("buildings.gpkg")].getFeature(feature_id)["m5_check"] == "saved edit"
    assert reopened[first.with_name("buildings.gpkg")].metadata().rights() == [
        DATASETS["tiris-buildings"].attribution
    ]
    assert reopened[first.with_name("schwarzplan.gpkg")].renderer().symbol().color().name() == "#000000"
    project.clear()
    return f"live {first_time:.2f}s, cache {second_time:.2f}s, rendered and reopened"


def verify_render(layer, background: QColor) -> None:
    settings = QgsMapSettings()
    settings.setDestinationCrs(layer.crs())
    settings.setLayers([layer])
    settings.setExtent(QgsRectangle(80350, 236550, 80450, 236650))
    settings.setBackgroundColor(background)
    settings.setOutputSize(QSize(128, 128))
    image = QImage(settings.outputSize(), QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(image)
    try:
        QgsMapRendererCustomPainterJob(settings, painter).renderSynchronously()
    finally:
        painter.end()
    colors = {image.pixelColor(x, y).rgba() for x in range(128) for y in range(128)}
    assert background.rgba() in colors and len(colors) > 1, layer.name()
    if background == QColor("white"):
        assert QColor("black").rgba() in colors, layer.name()


STEPS = ("site", "data", "sun", "building", "export")


def open_step(dock: QDockWidget, key: str) -> None:
    dock.findChild(QPushButton, f"PlotScoutStep_{key}").click()
    QCoreApplication.processEvents()


def verify_compact(dock: QDockWidget) -> None:
    dock.setFloating(True)
    try:
        dock.resize(320, 420)
        QCoreApplication.processEvents()
        scroll = dock.findChild(QScrollArea)
        action = dock.findChild(QPushButton, "PlotScoutRunAction")
        for key in STEPS:
            open_step(dock, key)
            for section in dock.findChildren(QToolButton):
                if section.objectName().startswith("PlotScoutMore_"):
                    section.setChecked(True)
            QCoreApplication.processEvents()
            assert dock.width() <= 320, (key, dock.width())
            assert scroll.horizontalScrollBar().maximum() == 0, key
            assert action.isVisible() == (key in ("site", "data")), key
        open_step(dock, "site")
        assert action.isVisible() and not action.visibleRegion().isEmpty()
    finally:
        dock.setFloating(False)
        QCoreApplication.processEvents()


def verify_study_area(dock: QDockWidget) -> None:
    project = QgsProject.instance()
    layer = QgsVectorLayer("Polygon?crs=EPSG:31254", "Smoke polygons", "memory")
    valid, invalid = QgsFeature(), QgsFeature()
    valid.setGeometry(QgsGeometry.fromWkt(
        "POLYGON ((80350 236550, 80450 236550, 80450 236650, 80350 236650, "
        "80350 236550))"
    ))
    invalid.setGeometry(
        QgsGeometry.fromWkt("POLYGON ((0 0, 100 100, 100 0, 0 100, 0 0))")
    )
    success, features = layer.dataProvider().addFeatures([valid, invalid])
    assert success
    valid_id, invalid_id = (feature.id() for feature in features)
    picker = dock.findChild(QgsMapLayerComboBox, "PlotScoutPolygonLayer")
    button = dock.findChild(QPushButton, "PlotScoutApplySelection")
    status = dock.findChild(QLabel, "PlotScoutStudyAreaStatus")
    assert picker is not None and button is not None and status is not None
    method = dock.findChild(QComboBox, "PlotScoutAreaMethod")
    assert method.currentData() == "rectangle", "Drawing is the start choice"
    method.setCurrentIndex(method.findData("layer"))
    assert not button.isEnabled(), "Apply should require one selected polygon"

    project.addMapLayer(layer)
    try:
        picker.setLayer(layer)
        layer.selectByIds([valid_id, invalid_id])
        assert not button.isEnabled(), "Multiple selections should disable Apply"
        layer.selectByIds([valid_id])
        assert button.isEnabled(), "A single selection should enable Apply"
        QTest.keyClick(button, Qt.Key.Key_Space)
        assert dock.study_area is not None, status.text()
        assert dock.study_area.crs_auth_id == "EPSG:31254"
        assert dock.study_area.area_m2 == 10_000
        assert "m²" in status.text(), status.text()

        layer.selectByIds([invalid_id])
        assert dock.study_area is None, "A new selection should invalidate the snapshot"
        button.click()
        assert dock.study_area is None, "An invalid polygon should be rejected"
        assert button.isEnabled(), "Validation failure should allow retry"
        layer.selectByIds([valid_id])
        button.click()
        assert dock.study_area is not None, "A valid retry should be accepted"
    finally:
        project.removeMapLayer(layer.id())
        project.setDirty(False)
    assert dock.study_area is None, "Layer removal should invalidate the snapshot"
    assert not button.isEnabled()


def verify_map_modes(dock: QDockWidget, live: bool, *, workflow: bool) -> str:
    canvas = qgis.utils.iface.mapCanvas()
    crs = QgsCoordinateReferenceSystem("EPSG:31254")
    QgsProject.instance().setCrs(crs)
    canvas.setDestinationCrs(crs)
    canvas.setExtent(QgsRectangle(80300, 236500, 80500, 236700))
    method = dock.findChild(QComboBox, "PlotScoutAreaMethod")
    capture = dock.findChild(QPushButton, "PlotScoutCaptureArea")
    status_text = dock.findChild(QLabel, "PlotScoutStudyAreaStatus")
    assert method is not None and capture is not None
    previous = canvas.mapTool()

    def click(x, y, button=Qt.MouseButton.LeftButton):
        screen = canvas.getCoordinateTransform().transform(x, y)
        QTest.mouseClick(
            canvas.viewport(), button, pos=QPoint(round(screen.x()), round(screen.y()))
        )

    method.setCurrentIndex(method.findData("draw"))
    capture.click()
    assert canvas.mapTool() != previous
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert dock.study_area is None and canvas.mapTool() == previous

    capture.click()
    click(80350, 236550)
    click(80450, 236550)
    click(80450, 236650)
    click(80350, 236650)
    click(80350, 236650, Qt.MouseButton.RightButton)
    assert dock.study_area is not None, status_text.text()
    assert 9900 < dock.study_area.area_m2 < 10100, dock.study_area
    assert canvas.mapTool() == previous

    method.setCurrentIndex(method.findData("rectangle"))
    assert dock.study_area is None
    capture.click()
    click(80350, 236550)
    assert dock.study_area is None and canvas.mapTool() != previous
    click(80450, 236650)
    assert dock.study_area is not None, status_text.text()
    assert 9800 < dock.study_area.area_m2 < 10200, dock.study_area
    assert canvas.mapTool() == previous

    method.setCurrentIndex(method.findData("sized"))
    assert dock.study_area is None
    width = dock.findChild(QDoubleSpinBox, "PlotScoutRectangleWidth")
    rotation = dock.findChild(QDoubleSpinBox, "PlotScoutRectangleRotation")
    capture.click()
    click(80400, 236600)
    assert dock.study_area is not None, status_text.text()
    assert abs(dock.study_area.area_m2 - 1500) < 0.01, dock.study_area
    width.setValue(80)
    rotation.setValue(30)
    assert abs(dock.study_area.area_m2 - 2400) < 0.01, dock.study_area
    name = dock.findChild(QLineEdit, "PlotScoutAreaName")
    name.setText("Smoke site")
    dock.findChild(QPushButton, "PlotScoutSaveArea").click()
    method.setCurrentIndex(method.findData("draw"))
    assert dock.study_area is None
    dock.findChild(QPushButton, "PlotScoutUseArea").click()
    assert abs(dock.study_area.area_m2 - 2400) < 0.01, status_text.text()
    dock.findChild(QPushButton, "PlotScoutDeleteArea").click()
    QgsProject.instance().setDirty(False)

    method.setCurrentIndex(method.findData("radius"))
    assert dock.study_area is None
    radius = dock.findChild(QSpinBox, "PlotScoutRadius")
    radius.setValue(50)
    capture.click()
    click(80400, 236600)
    assert dock.study_area is not None, status_text.text()
    assert 7800 < dock.study_area.area_m2 < 7900, dock.study_area
    assert canvas.mapTool() == previous
    radius.setValue(60)
    assert dock.study_area is None
    radius.setValue(50)
    capture.click()
    click(80400, 236600)
    return verify_datasets(dock, live) if workflow else ""


def write_sun_run(folder: Path) -> None:
    """Flat ground at 600 m with one 20 m block west of the middle, 1 m cells."""
    folder.mkdir(parents=True, exist_ok=True)
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(31254)
    ground = np.full((301, 301), 600.0)
    surface = ground.copy()
    surface[140:161, 100:121] += 20
    for name, values, step in (
        ("sun_terrain", ground, 1.0), ("sun_surface", surface, 1.0),
        ("horizon", np.full((301, 301), 600.0), 20.0),
    ):
        half = 301 * step / 2
        with gdal.GetDriverByName("GTiff").Create(
            str(folder / f"{name}.tif"), 301, 301, 1, gdal.GDT_Float32
        ) as raster:
            raster.SetGeoTransform((80400 - half, step, 0, 236600 + half, 0, -step))
            raster.SetSpatialRef(crs)
            raster.GetRasterBand(1).SetNoDataValue(-9999)
            raster.GetRasterBand(1).WriteArray(values)


def wait_for_calculation(dock: QDockWidget) -> None:
    deadline = perf_counter() + 30
    while dock._job.busy:
        assert perf_counter() < deadline, "Calculation did not finish"
        QCoreApplication.processEvents()
        sleep(0.01)
    QCoreApplication.processEvents()


def verify_design(dock: QDockWidget) -> str:
    """Steps 3 to 5 in the installed plugin, with a design drawn on the map."""
    project = QgsProject.instance()
    project.clear()
    canvas = qgis.utils.iface.mapCanvas()
    crs = QgsCoordinateReferenceSystem("EPSG:31254")
    project.setCrs(crs)
    canvas.setDestinationCrs(crs)
    canvas.setExtent(QgsRectangle(80300, 236500, 80500, 236700))
    reports = Path(os.environ["PLOTSCOUT_TEST_REPORT"]).parent
    run = reports / f"design-{os.environ['PLOTSCOUT_TEST_LANGUAGE']}" / "plotscout-20260101-000000-aaaaaa"
    write_sun_run(run)
    layer = QgsRasterLayer(str(run / "sun_surface.tif"), "surface", "gdal")
    layer.setCustomProperty("plotscout/role", "sun_surface")
    layer.setCustomProperty("plotscout/run", str(run))
    project.addMapLayer(layer)
    QCoreApplication.processEvents()

    def click(x, y, button=Qt.MouseButton.LeftButton):
        screen = canvas.getCoordinateTransform().transform(x, y)
        QTest.mouseClick(
            canvas.viewport(), button, pos=QPoint(round(screen.x()), round(screen.y()))
        )

    def button(name):
        widget = dock.findChild(QPushButton, name)
        assert widget is not None and widget.isEnabled(), name
        return widget

    assert dock.styleSheet() and (Path(sys.modules["plotscout"].__file__).parent
                                  / "ui" / "icons" / "check.svg").is_file()
    open_step(dock, "sun")
    button("PlotScoutSunShadow").click()
    wait_for_calculation(dock)
    assert "%" in dock.findChild(QLabel, "PlotScoutSunResult").text()

    open_step(dock, "building")
    button("PlotScoutDesignDraw").click()
    for x, y in ((80420, 236590), (80440, 236590), (80440, 236610), (80420, 236610)):
        click(x, y)
    QTest.keyClick(canvas, Qt.Key.Key_Return)
    figures = dock.findChild(QLabel, "PlotScoutDesignFigures").text()
    assert dock._building.design is not None, figures
    assert abs(dock._building.design.footprint[0][0] - 80420) < 2, dock._building.design
    button("PlotScoutDesignImpact").click()
    wait_for_calculation(dock)
    assert "m²" in dock.findChild(QLabel, "PlotScoutDesignResult").text()

    open_step(dock, "export")
    button("PlotScoutSceneExport").click()
    wait_for_calculation(dock)
    scenes = list(run.parent.glob("plotscout-scene-*/plotscout_scene.obj"))
    assert len(scenes) == 1 and scenes[0].stat().st_size > 10_000, (
        dock.findChild(QLabel, "PlotScoutSceneResult").text()
    )
    group = project.layerTreeRoot().findGroup("PlotScout")
    assert group is not None and len(group.findLayers()) == 3

    # A sized outline replaces the drawn one.
    open_step(dock, "building")
    shape = dock.findChild(QComboBox, "PlotScoutDesignShape")
    shape.setCurrentIndex(shape.findData("sized"))
    button("PlotScoutDesignDraw").click()
    click(80400, 236550)
    dock.findChild(QDoubleSpinBox, "PlotScoutDesignWidth").setValue(10)
    assert abs(dock._building.design.footprint[1][0]
               - dock._building.design.footprint[0][0] - 10) < 0.01, dock._building.design

    # The plugin is unloaded right after this: leave a calculation running.
    open_step(dock, "sun")
    button("PlotScoutSunHours").click()
    assert dock._job.busy
    return "design, shadow and 3D export"


def verify() -> str:
    window = qgis.utils.iface.mainWindow()
    # This offscreen test exercises the provider and layer lifecycle without a render job.
    qgis.utils.iface.mapCanvas().setRenderFlag(False)
    expected_steps, expected_region = (
        (("Standort", "Daten", "Sonne", "Gebäude", "Export"), "Tirol (Österreich)")
        if os.environ["PLOTSCOUT_TEST_LANGUAGE"] == "de"
        else (("Site", "Data", "Sun", "Building", "Export"), "Tyrol (Austria)")
    )

    def check_dock(live: bool = False, *, workflow: bool = False) -> str:
        actions = window.findChildren(QAction, "PlotScoutAction")
        assert len(actions) == 1, "Expected exactly one PlotScout action"
        action = actions[0]
        assert not action.icon().isNull(), "Toolbar action is missing its icon"
        action.trigger()
        dock = window.findChild(QDockWidget, "PlotScoutDock")
        assert dock is not None and not dock.isHidden(), "Dock did not open"
        for key, title in zip(STEPS, expected_steps):
            header = dock.findChild(QPushButton, f"PlotScoutStep_{key}")
            assert header is not None and title in header.text(), (key, header)
        study_area = dock.findChild(QWidget, "PlotScoutStudyArea")
        region = study_area.findChild(QLabel, "PlotScoutRegion")
        assert region is not None and region.text() == expected_region
        verify_compact(dock)
        verify_study_area(dock)
        result = verify_map_modes(dock, live, workflow=workflow)
        open_step(dock, "site")
        dock.close()
        action.trigger()
        assert window.findChildren(QDockWidget, "PlotScoutDock") == [dock]
        assert not dock.isHidden(), "Dock did not reopen"
        return result

    assert instance().installFromZipFile(os.environ["PLOTSCOUT_TEST_ARCHIVE"])
    assert qgis.utils.isPluginLoaded("plotscout"), "Installer did not activate PlotScout"
    plugin_file = Path(sys.modules["plotscout"].__file__).resolve()
    profile = Path(QgsApplication.qgisSettingsDirPath()).resolve()
    assert plugin_file.is_relative_to(profile / "python" / "plugins"), plugin_file
    result = check_dock(live=os.environ.get("PLOTSCOUT_TEST_LIVE_TERRAIN") == "1", workflow=True)

    result += " | " + verify_design(window.findChild(QDockWidget, "PlotScoutDock"))
    assert qgis.utils.unloadPlugin("plotscout")
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QgsProject.instance().clear()
    assert not window.findChildren(QAction, "PlotScoutAction")
    assert not window.findChildren(QDockWidget, "PlotScoutDock")
    assert qgis.utils.loadPlugin("plotscout")
    assert qgis.utils.startPlugin("plotscout")
    check_dock()
    assert qgis.utils.unloadPlugin("plotscout")
    return result


def run() -> None:
    report = Path(os.environ["PLOTSCOUT_TEST_REPORT"])
    try:
        result = verify()
    except Exception:
        report.write_text(traceback.format_exc(), encoding="utf-8")
        if qgis.utils.isPluginLoaded("plotscout"):
            qgis.utils.unloadPlugin("plotscout")
        QgsProject.instance().clear()
        QCoreApplication.exit(1)
    else:
        report.write_text(f"PASS {Qgis.QGIS_VERSION} | {result}", encoding="utf-8")
        QgsProject.instance().clear()
        QTimer.singleShot(0, QCoreApplication.quit)


QTimer.singleShot(500, run)

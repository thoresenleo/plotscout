# SPDX-License-Identifier: GPL-3.0-or-later
"""Coordinate bounded TIRIS jobs and publish one complete local run."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from threading import Event
from uuid import uuid4

from qgis.core import (
    Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsFillSymbol, QgsLineSymbol,
    QgsMessageLog, QgsPalLayerSettings, QgsProject, QgsRasterLayer, QgsRendererCategory,
    QgsSingleSymbolRenderer, QgsTask, QgsTextBufferSettings, QgsTextFormat, QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal

from ..cache.datasets import DatasetCache
from ..contracts import DatasetSpec, RunError, RunErrorCode, RunRequest, RunStage, RunStatus
from ..outputs.dxf import write_dxf
from ..outputs.features import write_features
from ..outputs.heights import add_building_heights
from ..outputs.mesh import MAX_MESH_CELLS, write_mesh
from ..outputs.model import MODIFICATIONS, DatasetOutput
from ..outputs.orthophoto import write_orthophoto
from ..outputs.plan import FILENAME as PLAN_FILENAME, write_plan
from ..outputs.terrain import write_context, write_terrain
from ..providers.tirol import (
    BUILDINGS, DATASETS, HORIZON, MAX_BYTES, ORTHOPHOTO, ORTHOPHOTO_MAX_BYTES, PARCELS,
    SUN_SURFACE, SUN_TERRAIN, SURFACE, TERRAIN, TERRAIN_TIMEOUT_MS, FeatureQuery,
    TerrainQuery, horizon_query, orthophoto_query, sun_query, surface_query, terrain_query,
    validate_request,
)
from .download import Download
from .features import FeatureDownload

# Elevation grids written whole, without the polygon mask.
_CONTEXT_ROLES = {
    SUN_TERRAIN.dataset_id: "sun_terrain",
    SUN_SURFACE.dataset_id: "sun_surface",
    HORIZON.dataset_id: "horizon",
}
# Inputs of the sun calculation, loaded hidden.
_HIDDEN_ROLES = frozenset(_CONTEXT_ROLES.values())


ROLE_PROPERTY = "plotscout/role"
RUN_PROPERTY = "plotscout/run"


@dataclass(frozen=True)
class _Job:
    spec: DatasetSpec
    query: TerrainQuery | FeatureQuery

    @property
    def suffix(self) -> str:
        return ".geojson" if isinstance(self.query, FeatureQuery) else ".tif"


@dataclass
class _Run:
    request: RunRequest
    jobs: tuple[_Job, ...]
    canceled: Event = field(default_factory=Event)
    outputs: list[DatasetOutput] = field(default_factory=list)
    scratch: TemporaryDirectory | None = None
    work: TemporaryDirectory | None = None
    directory: Path | None = None
    download: Download | FeatureDownload | None = None
    task: QgsTask | None = None

    @property
    def job(self) -> _Job:
        return self.jobs[len(self.outputs)]


def _working_directory(run: _Run) -> Path:
    if run.work is None:
        root = run.request.output_directory
        parent = next((path for path in (root, *root.parents) if path.exists()), root)
        run.work = TemporaryDirectory(prefix=".plotscout-", dir=parent)
        (Path(run.work.name) / "result").mkdir()
    return Path(run.work.name) / "result"


def _elevation_source(stage: Path, spec: DatasetSpec) -> Path:
    """Unmasked elevation model kept beside the result for heights at outlines."""
    return stage.parent / f"{spec.dataset_id}-source.tif"


def _write_job(task, run, source, from_cache, stage, canceled) -> DatasetOutput | None:
    job = run.job
    with TemporaryDirectory(prefix="dataset-", dir=stage.parent) as work:
        output = Path(work)
        if isinstance(job.query, FeatureQuery):
            result = write_features(
                run.request, job.query, source, output, from_cache=from_cache, canceled=canceled
            )
        elif job.spec.dataset_id in _CONTEXT_ROLES:
            result = write_context(
                job.query, source, output, from_cache=from_cache, canceled=canceled,
                spec=job.spec, role=_CONTEXT_ROLES[job.spec.dataset_id],
            )
        elif job.spec == ORTHOPHOTO:
            result = write_orthophoto(
                run.request, job.query, source, output, from_cache=from_cache, canceled=canceled
            )
        else:
            result = write_terrain(
                run.request, job.query, source, output, from_cache=from_cache,
                canceled=canceled, progress=task.setProgress, spec=job.spec,
            )
        if result is None or canceled():
            return None
        if (
            job.spec == TERRAIN and (run.request.dxf or run.request.building_heights)
            or job.spec == SURFACE and run.request.building_heights
        ):
            copyfile(source, _elevation_source(stage, job.spec))
        for item in result.files:
            (output / item.filename).rename(stage / item.filename)
        return result


def _commit(
    run: _Run, stage: Path, result: DatasetOutput, canceled: Callable[[], bool],
) -> None:
    outputs = [*run.outputs, result]
    terrain = next((entry.metadata for entry in outputs if entry.spec == TERRAIN), {})
    provenance = {
        **terrain,
        "datasets": {
            entry.spec.dataset_id: {
                **entry.metadata,
                "files": [item.filename for item in entry.files],
            }
            for entry in outputs
        },
    }
    attribution = TERRAIN.attribution
    drawn = "; ".join(dict.fromkeys(
        entry.spec.attribution for entry in sorted(
            outputs, key=lambda entry: -len(entry.spec.attribution)
        ) if entry.spec != ORTHOPHOTO
    )) or attribution
    if PARCELS.attribution in drawn:
        drawn = PARCELS.attribution
    if run.request.building_heights:
        buildings = next(entry for entry in outputs if entry.spec == BUILDINGS)
        item = next(item for item in buildings.files if item.role == "buildings")
        heights = add_building_heights(
            stage / item.filename, item.layer_name,
            _elevation_source(stage, TERRAIN), _elevation_source(stage, SURFACE), canceled,
        )
        if heights is None:
            return
        provenance["datasets"][BUILDINGS.dataset_id]["heights"] = heights
        buildings.metadata["geometry_description"] = (
            "Roof outlines with estimated heights from the surface and terrain models"
        )
    if run.request.mesh_formats:
        mesh = write_mesh(
            stage / "terrain.tif", run.request.mesh_formats, stage, attribution, canceled
        )
        if mesh is None:
            return
        provenance["mesh"] = mesh
    if run.request.dxf:
        source = _elevation_source(stage, TERRAIN)
        xmin, ymin = run.request.study_area.bounds[:2]
        drawing = write_dxf(
            outputs, stage, source if source.exists() else None, (xmin, ymin - 4),
            drawn, canceled,
        )
        if drawing is None:
            return
        provenance["dxf"] = drawing
    (stage / "source.json").write_text(
        json.dumps(provenance, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    root = run.request.output_directory
    root.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc)
    destination = root / f"plotscout-{timestamp:%Y%m%d-%H%M%S}-{uuid4().hex[:12]}"
    stage.rename(destination)
    run.directory = destination


def _process(
    task: QgsTask, run: _Run, cache: DatasetCache, downloaded: Path | None,
) -> DatasetOutput | None:
    def canceled() -> bool:
        return task.isCanceled() or run.canceled.is_set()

    if canceled():
        return None
    root = run.request.output_directory
    if root.exists() and not root.is_dir():
        raise RunError(RunErrorCode.OUTPUT)
    job = run.job
    try:
        source = downloaded or cache.lookup(job.query.url, job.suffix)
    except OSError:
        return None
    if source is None:
        return None
    try:
        stage = _working_directory(run)
        result = _write_job(task, run, source, downloaded is None, stage, canceled)
        if result is None or canceled():
            return None
        if downloaded is not None and not result.partial:
            try:
                cache.store(job.query.url, downloaded, job.suffix)
            except OSError:
                result = replace(result, cache_warning=True)
        if len(run.outputs) + 1 == len(run.jobs) and not canceled():
            _commit(run, stage, result, canceled)
        return result
    except RunError as error:
        if downloaded is None and error.code in (
            RunErrorCode.INVALID_RASTER, RunErrorCode.INVALID_FEATURES,
        ):
            try:
                source.unlink(missing_ok=True)
            except OSError:
                pass
            return None
        raise
    except OSError as error:
        raise RunError(RunErrorCode.OUTPUT) from error


class RunController(QObject):
    status_changed = pyqtSignal(object)
    datasets = DATASETS

    def __init__(
        self, project: QgsProject, cache_directory: Path, parent: QObject,
        *, endpoints: dict[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._project = project
        self._cache = DatasetCache(cache_directory)
        self._endpoints = endpoints or {}
        self._run: _Run | None = None
        self._closed = False
        project.cleared.connect(self.cancel)

    def _plan(self, request: RunRequest) -> tuple[_Job, ...]:
        validate_request(request)
        jobs = []
        for identifier in request.dataset_ids:
            spec = DATASETS[identifier]
            endpoint = self._endpoints.get(identifier, spec.source_url)
            if spec == TERRAIN:
                query = terrain_query(request, endpoint)
                if request.mesh_formats and query.width * query.height > MAX_MESH_CELLS:
                    raise RunError(RunErrorCode.MESH_LIMIT)
            elif spec == SURFACE:
                query = surface_query(request, endpoint)
            elif spec == ORTHOPHOTO:
                query = orthophoto_query(request, endpoint)
            elif spec in (SUN_TERRAIN, SUN_SURFACE):
                query = sun_query(request, endpoint, surface=spec == SUN_SURFACE)
            elif spec == HORIZON:
                query = horizon_query(request, endpoint)
            else:
                query = FeatureQuery(endpoint, spec, request.study_area.bounds)
            jobs.append(_Job(spec, query))
        return tuple(jobs)

    def start(self, request: RunRequest) -> None:
        if self._closed or self._run is not None:
            return
        try:
            jobs = self._plan(request)
        except RunError as error:
            self.status_changed.emit(RunStatus(RunStage.FAILED, error=error.code))
            return
        run = self._run = _Run(request, jobs)
        self._next(run)

    def _next(self, run: _Run) -> None:
        self._stage(RunStage.CACHE)
        self._schedule(run)

    def _stage(self, stage: RunStage, progress: int | None = None) -> None:
        run = self._run
        self.status_changed.emit(RunStatus(
            stage, progress=progress, dataset_id=run.job.spec.dataset_id
        ))

    def _schedule(self, run: _Run, downloaded: Path | None = None) -> None:
        run.task = QgsTask.fromFunction(
            "PlotScout site study", _process,
            on_finished=lambda error, result=None: self._processed(run, error, result),
            flags=QgsTask.CanCancel, run=run, cache=self._cache, downloaded=downloaded,
        )
        task = run.task
        task.progressChanged.connect(lambda value: self._analysis_progress(run, task, value))
        QgsApplication.taskManager().addTask(run.task)

    def _analysis_progress(self, run: _Run, task: QgsTask, value: float) -> None:
        if self._run is run and run.task is task and not run.canceled.is_set() and value > 0:
            self._stage(RunStage.ANALYZE, int(value))

    def _processed(self, run: _Run, error: Exception | None, result: DatasetOutput | None) -> None:
        if self._run is not run:
            return
        canceled = run.canceled.is_set() or run.task.isCanceled()
        run.task = None
        if canceled:
            self._finish(RunStatus(RunStage.CANCELED, output=run.directory))
        elif error is not None:
            code = error.code if isinstance(error, RunError) else RunErrorCode.UNEXPECTED
            self._fail(code)
        elif result is None:
            self._download(run)
        else:
            run.outputs.append(result)
            if run.directory is not None:
                self._publish(run)
            else:
                # A task added from inside another task's completion can stay
                # queued forever in QGIS, so the next job starts from the event loop.
                QTimer.singleShot(0, lambda: self._continue(run))

    def _continue(self, run: _Run) -> None:
        if self._run is not run:
            return
        if run.canceled.is_set():
            self._finish(RunStatus(RunStage.CANCELED, output=run.directory))
        else:
            self._next(run)

    def _download(self, run: _Run) -> None:
        try:
            if run.scratch is None:
                run.scratch = TemporaryDirectory(prefix="plotscout-download-")
        except OSError:
            self._fail(RunErrorCode.OUTPUT)
            return
        job = run.job
        source = Path(run.scratch.name) / f"{job.spec.dataset_id}{job.suffix}"
        if isinstance(job.query, FeatureQuery):
            download = FeatureDownload(job.query, source, self)
        else:
            if job.spec == ORTHOPHOTO:
                download = Download(job.query.url, source, self, max_bytes=ORTHOPHOTO_MAX_BYTES)
            else:
                download = Download(
                    job.query.url, source, self,
                    timeout_ms=TERRAIN_TIMEOUT_MS, max_bytes=MAX_BYTES,
                )
        run.download = download
        download.progress.connect(self._progress)
        download.finished.connect(lambda error: self._downloaded(run, source, error))
        self._stage(RunStage.DOWNLOAD)
        if run.canceled.is_set():
            self._downloaded(run, source, None)
            return
        download.start()

    def _progress(self, percent: int) -> None:
        if self._run is not None and not self._run.canceled.is_set():
            self._stage(RunStage.DOWNLOAD, percent if percent >= 0 else None)

    def _downloaded(self, run: _Run, source: Path, error: RunErrorCode | None) -> None:
        if self._run is not run:
            return
        run.download.deleteLater()
        run.download = None
        if run.canceled.is_set():
            self._finish(RunStatus(RunStage.CANCELED))
        elif error is not None:
            self._fail(error)
        else:
            self._stage(RunStage.PROCESS)
            self._schedule(run, source)

    def _publish(self, run: _Run) -> None:
        directory = run.directory
        language = QgsApplication.instance().translation().lower().replace("-", "_")
        german = language.split("_", 1)[0] == "de"
        titles = {
            "terrain": ("Terrain model", "Geländemodell"),
            "surface": ("Surface model", "Oberflächenmodell"),
            "contours": ("Contours", "Höhenlinien"),
            "slope": ("Slope (°)", "Hangneigung (°)"),
            "aspect": ("Aspect (°)", "Exposition (°)"),
            "buildings": ("Buildings (roof outlines)", "Gebäude (Dachumrisse)"),
            "roads": ("Roads and paths", "Straßen und Wege"),
            "figure_ground": ("Figure-ground", "Schwarzplan"),
            "parcels": ("Parcels", "Grundstücke"),
            "zoning": ("Zoning plan", "Flächenwidmung"),
            "flood_zones": ("Flood hazard zones (rivers)", "Gefahrenzonen (Flüsse)"),
            "flood_areas": ("Flood function areas", "Funktionsbereiche (Hochwasser)"),
            "orthophoto": ("Orthophoto", "Orthofoto"),
            "sun_terrain": ("Sun data: terrain", "Sonnendaten: Gelände"),
            "sun_surface": ("Sun data: surface", "Sonnendaten: Oberfläche"),
            "horizon": ("Sun data: mountains", "Sonnendaten: Berge"),
        }
        layers = []
        for result in run.outputs:
            for item in result.files:
                path = directory / item.filename
                title = titles[item.role][german]
                if item.role in ("terrain", "surface", "sun_terrain", "sun_surface"):
                    resolution = f"{result.metadata['resolution_m']:g}"
                    title += f" {resolution.replace('.', ',') if german else resolution} m"
                if item.layer_name is None:
                    layer = QgsRasterLayer(str(path), title, "gdal")
                else:
                    layer = QgsVectorLayer(f"{path}|layername={item.layer_name}", title, "ogr")
                if not layer.isValid() or layer.crs().authid() != "EPSG:31254":
                    self._fail(RunErrorCode.OUTPUT, output=path, dataset_id=result.spec.dataset_id)
                    return
                metadata = layer.metadata()
                metadata.setTitle(title)
                metadata.setRights([result.spec.attribution])
                metadata.setLicenses([f"CC BY 4.0 · {result.spec.license_url}"])
                details = result.metadata
                description = details.get("geometry_description", "")
                summary = [
                    result.spec.attribution,
                    result.spec.catalog_url,
                    f"License: CC BY 4.0 · {result.spec.license_url}",
                    f"Modified by PlotScout: {MODIFICATIONS[item.role]}",
                    description,
                ]
                if "elevation_datum" in details:
                    summary.append(f"Source elevation datum: {details['elevation_datum']}")
                metadata.setAbstract("\n".join(filter(None, summary)))
                layer.setMetadata(metadata)
                # A copied GeoPackage keeps its credit. GeoTIFFs carry GDAL tags.
                if item.layer_name is not None:
                    _, saved = layer.saveDefaultMetadata()
                    if not saved:
                        QgsMessageLog.logMessage(
                            f"dataset={result.spec.dataset_id} code=metadata_save_failed",
                            "PlotScout", Qgis.MessageLevel.Warning,
                        )
                _apply_style(layer, item.role)
                layer.setCustomProperty(ROLE_PROPERTY, item.role)
                layer.setCustomProperty(RUN_PROPERTY, str(directory))
                layers.append((item.role, layer))
            if result.cache_warning:
                QgsMessageLog.logMessage(
                    f"dataset={result.spec.dataset_id} code=cache_write_failed",
                    "PlotScout", Qgis.MessageLevel.Warning,
                )
        tree = self._project.layerTreeRoot()
        group = tree.findGroup("PlotScout")
        if group is None:
            # On top, so that a base map never covers the results.
            group = tree.insertGroup(0, "PlotScout")
        order = ["figure_ground", "roads", "buildings", "parcels", "contours", "flood_areas",
                 "flood_zones", "zoning", "slope", "aspect", "surface", "terrain", "orthophoto",
                 "sun_surface", "sun_terrain", "horizon"]
        layers.sort(key=lambda entry: order.index(entry[0]))
        self._project.addMapLayers([layer for _, layer in layers], False)
        has_photo = any(role == "orthophoto" for role, _ in layers)
        has_figure = any(role == "figure_ground" for role, _ in layers)
        for role, layer in layers:
            node = group.addLayer(layer)
            if (
                role in _HIDDEN_ROLES
                or has_photo and role in {"terrain", "surface", "slope", "aspect"}
                or has_figure and role == "buildings"
            ):
                node.setItemVisibilityChecked(False)
        if run.request.plan_paper:
            visible = [
                layer for _, layer in layers
                if group.findLayer(layer.id()).itemVisibilityChecked()
            ]
            try:
                self._write_plan(run, visible, layers, german)
            except (RunError, OSError):
                self._fail(RunErrorCode.OUTPUT, output=directory / PLAN_FILENAME)
                return
        stage = RunStage.PARTIAL if any(result.partial for result in run.outputs) else RunStage.COMPLETE
        self._finish(RunStatus(
            stage,
            output=directory / run.outputs[0].files[0].filename,
            from_cache=all(result.from_cache for result in run.outputs),
            coverage_unknown=any(result.metadata["coverage"] == "unknown" for result in run.outputs),
        ))

    def _write_plan(self, run: _Run, visible: list, layers: list, german: bool) -> None:
        roles = {role for role, _ in layers}
        credits = dict.fromkeys(result.spec.attribution for result in run.outputs)
        if PARCELS.attribution in credits:
            # The cadastre credit already names Land Tirol.
            credits.pop(TERRAIN.attribution, None)
        credit = " · ".join(credits)
        credit += " · CC BY 4.0, " + ("bearbeitet" if german else "modified")
        warning = ""
        if roles & {"flood_zones", "flood_areas"}:
            warning = (
                "Nur Flusshochwasser, ohne Wildbach- und Lawinenzonen."
                if german else "River floods only, without torrent and avalanche zones."
            )
        write_plan(
            self._project, visible, run.request.study_area, run.directory / PLAN_FILENAME,
            run.request.plan_paper, credit, german, warning,
            tuple(layer for role, layer in layers
                  if role in ("zoning", "flood_zones", "flood_areas") and layer.featureCount()),
        )

    def cancel(self) -> None:
        run = self._run
        if run is None or run.canceled.is_set():
            return
        run.canceled.set()
        if not self._closed:
            self._stage(RunStage.CANCELING)
        if run.download is not None:
            run.download.cancel()
        elif run.task is not None:
            run.task.cancel()

    def shutdown(self) -> None:
        self._closed = True
        self._project.cleared.disconnect(self.cancel)
        if self._run is None:
            self.deleteLater()
        else:
            self.cancel()

    def _fail(
        self, error: RunErrorCode, output: Path | None = None, dataset_id: str | None = None
    ) -> None:
        identifier = dataset_id or self._run.job.spec.dataset_id
        QgsMessageLog.logMessage(
            f"dataset={identifier} code={error.value}", "PlotScout", Qgis.MessageLevel.Warning
        )
        self._finish(RunStatus(RunStage.FAILED, error=error, output=output, dataset_id=identifier))

    def _finish(self, status: RunStatus) -> None:
        run, self._run = self._run, None
        for temporary in (run.scratch, run.work):
            if temporary is not None:
                try:
                    temporary.cleanup()
                except OSError:
                    QgsMessageLog.logMessage(
                        "code=staging_cleanup_failed", "PlotScout", Qgis.MessageLevel.Warning
                    )
        if self._closed:
            self.deleteLater()
        else:
            self.status_changed.emit(status)


def _categories(layer, expression: str, classes: tuple) -> None:
    german = QgsApplication.instance().translation().lower().startswith("de")
    categories = [
        QgsRendererCategory(value, QgsFillSymbol.createSimple({
            "color": color, "outline_color": "80,80,80,255", "outline_width": "0.2",
        }), label[german])
        for value, color, label in classes
    ]
    layer.setRenderer(QgsCategorizedSymbolRenderer(expression, categories))


def _labels(layer, field_name: str) -> None:
    settings = QgsPalLayerSettings()
    settings.fieldName = field_name
    text = QgsTextFormat()
    text.setSize(8)
    halo = QgsTextBufferSettings()
    halo.setEnabled(True)
    halo.setSize(0.8)
    text.setBuffer(halo)
    settings.setFormat(text)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)


# Zoning object codes share these prefixes. The first match wins.
_ZONING = (
    ("BW", "246,157,126,170", ("Residential", "Wohngebiet")),
    ("BK", "230,60,60,170", ("Core area", "Kerngebiet")),
    ("BT", "255,200,50,170", ("Tourism", "Tourismusgebiet")),
    ("BM", "156,156,156,170", ("Mixed", "Mischgebiet")),
    ("BL", "153,119,93,170", ("Agricultural mixed", "Landwirtschaftliches Mischgebiet")),
    ("BG", "223,115,255,170", ("Commercial and industrial", "Gewerbe und Industrie")),
    ("BV", "255,127,80,170", ("Reserved land", "Vorbehaltsfläche")),
    ("S", "153,158,79,170", ("Special use", "Sonderfläche")),
    ("FL ", "160,200,120,90", ("Open land", "Freiland")),
    ("FG", "190,232,255,170", ("Water", "Gewässer")),
    ("V", "255,255,190,170", ("Transport", "Verkehrsfläche")),
    ("F", "210,210,210,170", ("Transport and other open land", "Verkehr und sonstiges Freiland")),
)


def _apply_style(layer, role: str) -> None:
    if role == "zoning":
        rules = " ".join(
            f"WHEN concat(\"OBJEKT\", ' ') LIKE '{prefix}%' THEN '{prefix.strip()}'"
            for prefix, _, _ in _ZONING
        )
        if layer.fields().indexOf("OBJEKT") >= 0:
            _categories(layer, f"CASE {rules} ELSE '' END", (
                *((prefix.strip(), color, label) for prefix, color, label in _ZONING),
                ("", "255,255,255,0", ("Other", "Sonstiges")),
            ))
            _labels(layer, "BESCHTXT")
        return
    if role in ("flood_zones", "flood_areas"):
        classes = (
            (1, "255,0,0,110", ("Red zone", "Rote Zone")),
            (2, "255,230,0,110", ("Yellow zone", "Gelbe Zone")),
        ) if role == "flood_zones" else (
            (1, "255,150,0,110", ("Red-yellow area", "Rot-gelber Bereich")),
            (2, "60,120,230,110", ("Blue area", "Blauer Bereich")),
        )
        if layer.fields().indexOf("L_KATEGO") >= 0:
            _categories(layer, "L_KATEGO", classes)
        return
    if role == "parcels":
        symbol = QgsFillSymbol.createSimple({
            "style": "no", "outline_color": "60,60,60,255", "outline_width": "0.2",
        })
        if layer.fields().indexOf("GNR") >= 0:
            _labels(layer, "GNR")
    elif role == "figure_ground":
        symbol = QgsFillSymbol.createSimple({"color": "0,0,0,255", "outline_style": "no"})
    elif role == "buildings":
        symbol = QgsFillSymbol.createSimple({
            "color": "217,180,123,180", "outline_color": "94,69,38,255",
        })
    elif role == "roads":
        symbol = QgsLineSymbol.createSimple({"line_color": "180,75,43,255", "line_width": "0.35"})
    else:
        return
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))

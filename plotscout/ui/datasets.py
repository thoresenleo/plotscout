# SPDX-License-Identifier: GPL-3.0-or-later
"""Native dataset, analysis and output controls."""

from collections.abc import Callable
from math import ceil
from pathlib import Path

from qgis.core import QgsProject, QgsSettings
from qgis.gui import QgsFileWidget
from qgis.PyQt.QtCore import QLocale, QObject, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..contracts import RunErrorCode, RunRequest, RunStage, RunStatus, StudyArea, TerrainAnalysis
from ..providers.tirol import (
    ATTRIBUTION, BUILDINGS, FLOOD_AREAS, FLOOD_ZONES, LICENSE_URL, PARCELS, VECTOR_DATASETS,
    ZONING, ORTHOPHOTO, ORTHOPHOTO_RESOLUTIONS_M, REGION_ID, ROADS,
    CADASTRE_ATTRIBUTION, MAX_PIXELS, SURFACE, TERMS_URL, TERRAIN, TERRAIN_RESOLUTIONS_M,
    HORIZON_RADIUS_M, HORIZON_RESOLUTION_M, SUN_BUFFER_M, SUN_DATASETS, SUN_RESOLUTIONS_M,
)
from ..outputs.mesh import MAX_MESH_CELLS
from ..workflow.run import RunController
from .steps import Section, note, primary

_ERRORS = {
    RunErrorCode.INVALID_REQUEST: (
        "Check the study area, dataset and output folder.",
        "Prüfen Sie Untersuchungsgebiet, Datensatz und Ausgabeordner.",
    ),
    RunErrorCode.REQUEST_LIMIT: (
        "The request exceeds the raster limit. Choose a coarser elevation or sun "
        "resolution or a smaller area.",
        "Die Anfrage überschreitet das Rasterlimit. Wählen Sie eine gröbere Höhen- oder "
        "Sonnenauflösung oder ein kleineres Gebiet.",
    ),
    RunErrorCode.DEPENDENCY: (
        "Select the source dataset for the chosen analysis.",
        "Wählen Sie den Quelldatensatz für die gewählte Analyse.",
    ),
    RunErrorCode.ORTHOPHOTO_LIMIT: (
        "The orthophoto exceeds the pixel limit. Choose a lower resolution or smaller area.",
        "Das Orthofoto überschreitet das Pixellimit. Wählen Sie eine gröbere Auflösung "
        "oder ein kleineres Gebiet.",
    ),
    RunErrorCode.FEATURE_LIMIT: (
        "Too many features for one download. Choose a smaller area.",
        "Zu viele Objekte für einen Abruf. Wählen Sie ein kleineres Gebiet.",
    ),
    RunErrorCode.INVALID_FEATURES: (
        "TIRIS returned incomplete or invalid feature data. Try again.",
        "TIRIS hat unvollständige oder ungültige Vektordaten geliefert. Versuchen Sie es erneut.",
    ),
    RunErrorCode.TIMEOUT: (
        "The download timed out. Try again.",
        "Der Download hat zu lange gedauert. Versuchen Sie es erneut.",
    ),
    RunErrorCode.NETWORK: (
        "The TIRIS service could not be reached. Check the connection and try again.",
        "Der TIRIS-Dienst ist nicht erreichbar. "
        "Prüfen Sie die Verbindung und versuchen Sie es erneut.",
    ),
    RunErrorCode.SERVICE_RESPONSE: (
        "The TIRIS service rejected the request. Check the area or try again later.",
        "Der TIRIS-Dienst hat die Anfrage abgelehnt. "
        "Prüfen Sie das Gebiet oder versuchen Sie es später erneut.",
    ),
    RunErrorCode.TRANSFER_LIMIT: (
        "The download exceeds the transfer limit. Choose a smaller area.",
        "Der Download überschreitet das Übertragungslimit. Wählen Sie ein kleineres Gebiet.",
    ),
    RunErrorCode.INVALID_RASTER: (
        "The service did not return the expected GeoTIFF. Try again later.",
        "Der Dienst hat kein passendes GeoTIFF geliefert. Versuchen Sie es später erneut.",
    ),
    RunErrorCode.NO_COVERAGE: (
        "The service supplied no raster data for this area.",
        "Der Dienst hat für dieses Gebiet keine Rasterdaten geliefert.",
    ),
    RunErrorCode.NO_CELLS: (
        "The polygon contains no pixel centers at this resolution. Choose a larger area.",
        "Im Polygon liegen bei dieser Auflösung keine Pixelmittelpunkte. Wählen Sie ein größeres Gebiet.",
    ),
    RunErrorCode.OUTPUT: (
        "The result could not be written or opened. Check the output folder.",
        "Das Ergebnis konnte nicht gespeichert oder geöffnet werden. Prüfen Sie den Ausgabeordner.",
    ),
    RunErrorCode.ANALYSIS_FAILED: (
        "Terrain analysis failed. See the PlotScout message log.",
        "Die Geländeauswertung ist fehlgeschlagen. Prüfen Sie das PlotScout-Protokoll.",
    ),
    RunErrorCode.CONTOUR_LIMIT: (
        "Too many contour levels. Increase the contour interval.",
        "Zu viele Höhenlinien-Stufen. Vergrößern Sie den Höhenlinienabstand.",
    ),
    RunErrorCode.MESH_LIMIT: (
        "The 3D terrain has too many cells. Choose a coarser resolution or a smaller area.",
        "Das 3D-Gelände hat zu viele Zellen. Wählen Sie eine gröbere Auflösung "
        "oder ein kleineres Gebiet.",
    ),
    RunErrorCode.HEIGHT_RESOLUTION: (
        "Building heights require an elevation resolution of 0.5 or 1 m.",
        "Gebäudehöhen brauchen eine Höhenauflösung von 0,5 oder 1 m.",
    ),
    RunErrorCode.UNEXPECTED: (
        "The run failed. See the PlotScout message log.",
        "Die Verarbeitung ist fehlgeschlagen. Prüfen Sie das PlotScout-Protokoll.",
    ),
}

_RUNNING = {
    RunStage.CACHE: ("Checking local cache…", "Lokaler Cache wird geprüft …"),
    RunStage.DOWNLOAD: ("Downloading…", "Download läuft …"),
    RunStage.PROCESS: ("Clipping and saving…", "Zuschnitt und Speicherung laufen …"),
    RunStage.ANALYZE: ("Calculating terrain analyses…", "Geländeanalysen werden berechnet …"),
    RunStage.CANCELING: ("Canceling…", "Abbruch läuft …"),
}


_SETTINGS = "PlotScout/dock/"

_DATASET_LABELS = {
    TERRAIN.dataset_id: ("Terrain model", "Geländemodell"),
    SURFACE.dataset_id: ("Surface model", "Oberflächenmodell"),
    BUILDINGS.dataset_id: ("Buildings (roof outlines)", "Gebäude (Dachumrisse)"),
    ROADS.dataset_id: ("Roads and paths", "Straßen und Wege"),
    ORTHOPHOTO.dataset_id: ("Orthophoto", "Orthofoto"),
    PARCELS.dataset_id: ("Parcels", "Grundstücke"),
    ZONING.dataset_id: ("Zoning plan", "Flächenwidmung"),
    FLOOD_ZONES.dataset_id: ("Flood hazard zones", "Gefahrenzonen Hochwasser"),
    FLOOD_AREAS.dataset_id: ("Flood function areas", "Funktionsbereiche Hochwasser"),
    **{spec.dataset_id: ("Sun data", "Sonnendaten") for spec in SUN_DATASETS},
}


class DatasetControls(QObject):
    busy_changed = pyqtSignal(bool)

    def __init__(
        self,
        parent: QWidget,
        controller: RunController,
        label: Callable[[str, str], str],
        form: QVBoxLayout,
        footer: QVBoxLayout,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._label = label
        self._study_area: StudyArea | None = None
        self._busy = False

        self._data = QWidget()
        data_layout = QVBoxLayout(self._data)
        data_layout.setContentsMargins(0, 0, 0, 0)
        more = Section(label("More data", "Weitere Daten"), "PlotScoutMore_data")
        self._datasets = {}
        for spec, name, basic in (
            (TERRAIN, "Terrain", True), (SURFACE, "Surface", True),
            (BUILDINGS, "Buildings", True), (ROADS, "Roads", False),
            (ORTHOPHOTO, "Orthophoto", True), (PARCELS, "Parcels", False),
            (ZONING, "Zoning", False), (FLOOD_ZONES, "FloodZones", False),
            (FLOOD_AREAS, "FloodAreas", False),
        ):
            option = QCheckBox(label(*_DATASET_LABELS[spec.dataset_id]))
            option.setObjectName(f"PlotScout{name}Dataset")
            self._datasets[spec.dataset_id] = option
            (data_layout if basic else more.content).addWidget(option)
        self._sun = QCheckBox(label("Sun data", "Sonnendaten"))
        self._sun.setObjectName("PlotScoutSunDataset")
        self._sun.setToolTip(label(
            "For steps 3 to 5: terrain and surface with 200 m around the area, and the "
            "mountains up to 10 km.",
            "Für die Schritte 3 bis 5: Gelände und Oberfläche mit 200 m Umgebung und die "
            "Berge bis 10 km.",
        ))
        data_layout.addWidget(self._sun)
        data_layout.addWidget(note(label(
            "Sun data also loads the surroundings and the mountains.",
            "Sonnendaten laden auch die Umgebung und die Berge mit.",
        ), muted=True))
        self._sun_resolution = QComboBox()
        self._sun_resolution.setObjectName("PlotScoutSunResolution")
        for resolution in SUN_RESOLUTIONS_M:
            text = f"{resolution:g} m"
            self._sun_resolution.addItem(label(text, text.replace(".", ",")), resolution)
        self._sun_resolution.setCurrentIndex(SUN_RESOLUTIONS_M.index(1.0))
        self._sun_label = QLabel(label("Sun data resolution", "Auflösung der Sonnendaten"))
        self._sun_label.setBuddy(self._sun_resolution)
        data_layout.addWidget(self._sun_label)
        data_layout.addWidget(self._sun_resolution)
        self._show_sun_settings(False)
        self._sun.toggled.connect(self._show_sun_settings)
        self._hazard_note = QLabel(label(
            "River floods only. Torrent and avalanche zones are missing. "
            "An empty layer does not mean the site is safe.",
            "Nur Hochwasser an Flüssen. Wildbach- und Lawinenzonen fehlen. "
            "Ein leerer Layer heißt nicht, dass der Ort sicher ist.",
        ))
        self._hazard_note.setObjectName("PlotScoutHazardNote")
        self._hazard_note.setWordWrap(True)
        self._hazard_note.setVisible(False)
        more.content.addWidget(self._hazard_note)
        for spec in (FLOOD_ZONES, FLOOD_AREAS):
            self._datasets[spec.dataset_id].toggled.connect(self._show_hazard_note)
        for spec, tip in (
            (TERRAIN, ("Ground heights without buildings and trees.",
                       "Geländehöhen ohne Gebäude und Bäume.")),
            (BUILDINGS, ("Roof outlines, not wall footprints.",
                         "Dachumrisse, keine Wandgrundrisse.")),
            (ROADS, ("Centerlines of roads and paths.", "Mittellinien von Straßen und Wegen.")),
            (ORTHOPHOTO, ("Current aerial photo.", "Aktuelles Luftbild.")),
            (ZONING, ("Zoning plan of the municipalities. Information only.",
                      "Flächenwidmungsplan der Gemeinden. Nur zur Information.")),
            (FLOOD_ZONES, ("Red and yellow zones along rivers.",
                           "Rote und gelbe Zonen an Flüssen.")),
            (FLOOD_AREAS, ("Red-yellow and blue areas along rivers.",
                           "Rot-gelbe und blaue Bereiche an Flüssen.")),
        ):
            self._datasets[spec.dataset_id].setToolTip(label(*tip))
        self._datasets[PARCELS.dataset_id].setToolTip(label(
            "Parcel outlines and numbers. Not a legal boundary survey.",
            "Grundstücksgrenzen und -nummern. Keine rechtsverbindliche Grenze.",
        ))
        self._datasets[SURFACE.dataset_id].setToolTip(label(
            "Heights including buildings and trees.", "Höhen mit Gebäuden und Bäumen."
        ))
        self._terrain_resolution = QComboBox()
        self._terrain_resolution.setObjectName("PlotScoutTerrainResolution")
        for resolution in TERRAIN_RESOLUTIONS_M:
            text = f"{resolution:g} m"
            self._terrain_resolution.addItem(label(text, text.replace(".", ",")), resolution)
        self._terrain_resolution.setCurrentIndex(TERRAIN_RESOLUTIONS_M.index(5.0))
        self._terrain_label = QLabel(label("Elevation resolution", "Höhenauflösung"))
        self._terrain_label.setBuddy(self._terrain_resolution)
        data_layout.addWidget(self._terrain_label)
        data_layout.addWidget(self._terrain_resolution)
        self._show_terrain_settings()
        for spec in (TERRAIN, SURFACE):
            self._datasets[spec.dataset_id].toggled.connect(self._show_terrain_settings)
        self._photo_resolution = QComboBox()
        self._photo_resolution.setObjectName("PlotScoutOrthophotoResolution")
        for resolution in ORTHOPHOTO_RESOLUTIONS_M:
            text = f"{resolution:g} m"
            self._photo_resolution.addItem(label(text, text.replace(".", ",")), resolution)
        self._photo_resolution.setCurrentIndex(1)
        self._photo_label = QLabel(label("Orthophoto resolution", "Orthofoto-Auflösung"))
        self._photo_label.setBuddy(self._photo_resolution)
        data_layout.addWidget(self._photo_label)
        data_layout.addWidget(self._photo_resolution)
        self._show_photo_settings(False)
        self._datasets[ORTHOPHOTO.dataset_id].toggled.connect(self._show_photo_settings)
        analysis = Section(label("Terrain analyses", "Auswertungen"), "PlotScoutMore_analysis")
        analyses = analysis.content
        self._choices = {}
        for kind, captions in (
            (TerrainAnalysis.CONTOURS, ("&Contours", "&Höhenlinien")),
            (TerrainAnalysis.SLOPE, ("&Slope (°)", "Hang&neigung (°)")),
            (TerrainAnalysis.ASPECT, ("As&pect (°)", "&Exposition (°)")),
        ):
            option = QCheckBox(label(*captions))
            option.setObjectName(f"PlotScoutAnalysis_{kind.value}")
            self._choices[kind] = option
            analyses.addWidget(option)
        self._interval_label = QLabel(label("Contour interval", "Höhenlinienabstand"))
        self._interval = QDoubleSpinBox()
        self._interval.setObjectName("PlotScoutContourInterval")
        self._interval.setDecimals(1)
        self._interval.setRange(0.5, 1000)
        self._interval.setSingleStep(0.5)
        self._interval.setValue(1)
        self._interval.setSuffix(" m")
        self._interval_label.setBuddy(self._interval)
        analyses.addWidget(self._interval_label)
        analyses.addWidget(self._interval)
        self._figure = QCheckBox(label("Figure-ground from buildings", "Schwarzplan aus Gebäuden"))
        self._figure.setObjectName("PlotScoutFigureGround")
        analyses.addWidget(self._figure)
        self._heights = QCheckBox(label("Building heights", "Gebäudehöhen"))
        self._heights.setObjectName("PlotScoutBuildingHeights")
        self._heights.setToolTip(label(
            "Estimated from surface minus terrain model. Needs buildings, both "
            "elevation models and 0.5 or 1 m.",
            "Geschätzt aus Oberflächen- minus Geländemodell. Braucht Gebäude, beide "
            "Höhenmodelle und 0,5 oder 1 m.",
        ))
        analyses.addWidget(self._heights)
        self._choices[TerrainAnalysis.CONTOURS].toggled.connect(self._show_interval)
        self._show_interval(False)

        self._folder = QgsFileWidget()
        self._folder.setObjectName("PlotScoutOutputDirectory")
        self._folder.setStorageMode(QgsFileWidget.StorageMode.GetDirectory)
        folder_label = QLabel(label("Output &folder", "Ausgabe&ordner"))
        folder_label.setBuddy(self._folder.lineEdit())
        self._folder.lineEdit().setAccessibleName(label("Output folder", "Ausgabeordner"))
        data_layout.addWidget(folder_label)
        data_layout.addWidget(self._folder)

        output = Section(label("Output formats", "Ausgabeformate"), "PlotScoutMore_output")
        output_layout = output.content
        self._dxf = QCheckBox(label("&DXF for CAD", "&DXF für CAD"))
        self._dxf.setObjectName("PlotScoutDxf")
        self._dxf.setToolTip(label(
            "Contours, buildings and roads in one file (site.dxf). "
            "Heights need the terrain model.",
            "Höhenlinien, Gebäude und Straßen in einer Datei (site.dxf). "
            "Höhen brauchen das Geländemodell.",
        ))
        output_layout.addWidget(self._dxf)
        plan_label = QLabel(label("Site &plan as PDF", "Lage&plan als PDF"))
        self._plan = QComboBox()
        self._plan.setObjectName("PlotScoutPlan")
        self._plan.addItem(label("None", "Keiner"), "")
        for paper in ("A4", "A3"):
            self._plan.addItem(f"{paper} {label('landscape', 'quer')}", paper)
        plan_label.setBuddy(self._plan)
        output_layout.addWidget(plan_label)
        output_layout.addWidget(self._plan)
        self._meshes = {}
        for name, text in (("obj", "&OBJ"), ("stl", "S&TL")):
            option = QCheckBox(label(f"3D terrain as {name.upper()}",
                                     f"3D-Gelände als {name.upper()}"))
            option.setObjectName(f"PlotScoutMesh_{name}")
            option.setToolTip(label(
                "Terrain surface in metres, without walls or base.",
                "Geländeoberfläche in Metern, ohne Wände und Sockel.",
            ))
            self._meshes[name] = option
            output_layout.addWidget(option)

        terms = label("Terms of use", "Nutzungsbedingungen")
        credit = QLabel(
            f'{ATTRIBUTION}<br>{CADASTRE_ATTRIBUTION.split(";")[0]}<br><a href="{LICENSE_URL}">CC BY 4.0</a> · '
            f'<a href="{TERMS_URL}">{terms}</a>'
        )
        credit.setObjectName("PlotScoutDataCredit")
        credit.setTextFormat(Qt.TextFormat.RichText)
        credit.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        credit.setOpenExternalLinks(True)
        credit.setWordWrap(True)
        self._sections = (more, analysis, output)
        for section in self._sections:
            data_layout.addWidget(section)
        data_layout.addWidget(credit)
        form.addWidget(self._data)

        self._status = QLabel()
        self._status.setObjectName("PlotScoutRunStatus")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        footer.addWidget(self._status)

        self._progress = QProgressBar()
        self._progress.setAccessibleName(label("Processing progress", "Verarbeitungsfortschritt"))
        self._progress.hide()
        footer.addWidget(self._progress)

        self._estimate = QLabel()
        self._estimate.setObjectName("PlotScoutEstimate")
        self._estimate.setWordWrap(True)
        self._estimate.setVisible(False)
        footer.addWidget(self._estimate)
        self._button = primary(QPushButton())
        self._button.setObjectName("PlotScoutRunAction")
        footer.addWidget(self._button)
        self._button.clicked.connect(self._activate)
        for option in (
            *self._datasets.values(), *self._choices.values(), self._figure, self._dxf,
            self._heights, self._sun, *self._meshes.values(),
        ):
            option.toggled.connect(self._input_changed)
        self._folder.fileChanged.connect(self._input_changed)
        self._terrain_resolution.currentIndexChanged.connect(self._input_changed)
        self._photo_resolution.currentIndexChanged.connect(self._input_changed)
        self._sun_resolution.currentIndexChanged.connect(self._input_changed)
        controller.status_changed.connect(self._render)
        project = QgsProject.instance()
        project.fileNameChanged.connect(self._suggest_folder)
        project.cleared.connect(self._suggest_folder)
        self._restore_settings()
        self._open_used_sections()
        self._suggest_folder()

    def _open_used_sections(self) -> None:
        """Remembered choices must not stay hidden in a folded section."""
        for section in self._sections:
            if any(box.isChecked() for box in section.body.findChildren(QCheckBox)):
                section.set_expanded(True)

    def output_directory(self) -> Path | None:
        path = Path(self._folder.filePath())
        return path if path.is_absolute() else None

    def select_sun_data(self) -> None:
        """Tick what the sun and building steps need. Loading stays a separate click."""
        if not self._busy:
            self._sun.setChecked(True)
            self._datasets[BUILDINGS.dataset_id].setChecked(True)

    def set_study_area(self, area: StudyArea | None) -> None:
        self._study_area = area
        self._input_changed()

    def _show_interval(self, enabled: bool) -> None:
        self._interval_label.setVisible(enabled)
        self._interval.setVisible(enabled)

    def _show_hazard_note(self, *_args) -> None:
        self._hazard_note.setVisible(any(
            self._datasets[spec.dataset_id].isChecked() for spec in (FLOOD_ZONES, FLOOD_AREAS)
        ))

    def _show_terrain_settings(self, *_args) -> None:
        enabled = any(
            self._datasets[spec.dataset_id].isChecked() for spec in (TERRAIN, SURFACE)
        )
        self._terrain_label.setVisible(enabled)
        self._terrain_resolution.setVisible(enabled)

    def _show_photo_settings(self, enabled: bool) -> None:
        self._photo_label.setVisible(enabled)
        self._photo_resolution.setVisible(enabled)

    def _show_sun_settings(self, enabled: bool) -> None:
        self._sun_label.setVisible(enabled)
        self._sun_resolution.setVisible(enabled)

    def _suggest_folder(self) -> None:
        filename = QgsProject.instance().fileName()
        path = Path(filename)
        self._folder.setFilePath(
            str(path.parent / "PlotScout") if path.is_absolute()
            else QgsSettings().value(_SETTINGS + "folder", "", type=str)
        )
        self._input_changed()

    def _checkboxes(self) -> tuple[QCheckBox, ...]:
        return (
            *self._datasets.values(), self._sun, *self._choices.values(), self._figure,
            self._heights, self._dxf, *self._meshes.values(),
        )

    def _combos(self) -> tuple[tuple[QComboBox, type], ...]:
        return (
            (self._terrain_resolution, float), (self._photo_resolution, float), (self._plan, str),
            (self._sun_resolution, float),
        )

    def _save_settings(self) -> None:
        """Remember the choices of a started run in the local QGIS profile."""
        settings = QgsSettings()
        for option in self._checkboxes():
            settings.setValue(_SETTINGS + option.objectName(), option.isChecked())
        for combo, _ in self._combos():
            settings.setValue(_SETTINGS + combo.objectName(), combo.currentData())
        settings.setValue(_SETTINGS + self._interval.objectName(), self._interval.value())
        settings.setValue(_SETTINGS + "folder", self._folder.filePath())

    def _restore_settings(self) -> None:
        settings = QgsSettings()
        for option in self._checkboxes():
            key = _SETTINGS + option.objectName()
            option.setChecked(settings.value(key, option.isChecked(), type=bool))
        for combo, kind in self._combos():
            key = _SETTINGS + combo.objectName()
            index = combo.findData(settings.value(key, combo.currentData(), type=kind))
            if index >= 0:
                combo.setCurrentIndex(index)
        key = _SETTINGS + self._interval.objectName()
        self._interval.setValue(settings.value(key, self._interval.value(), type=float))

    def _raster_size(self) -> tuple[str, str]:
        """Describe the requested rasters and name an exceeded limit, before any download."""
        if self._study_area is None:
            return "", ""
        label = self._label
        xmin, ymin, xmax, ymax = self._study_area.bounds

        def pixels(step: float, margin: int) -> int:
            return (ceil((xmax - xmin) / step) + margin) * (ceil((ymax - ymin) / step) + margin)

        def millions(count: int) -> str:
            # The plugin language decides the decimal mark, as everywhere in the dock.
            return QLocale(label("en", "de")).toString(count / 1_000_000, "f", 2)

        parts, problem, megabytes = [], "", 0.0
        models = sum(
            self._datasets[spec.dataset_id].isChecked() for spec in (TERRAIN, SURFACE)
        )
        if models:
            cells = pixels(self._terrain_resolution.currentData(), 3)
            megabytes += models * cells * 4 / 1_000_000
            parts.append(label(f"elevation {millions(cells)} million cells",
                               f"Höhen {millions(cells)} Mio. Zellen"))
            if cells > MAX_PIXELS:
                problem = label("Too large: choose a coarser elevation resolution.",
                                "Zu groß: Wählen Sie eine gröbere Höhenauflösung.")
            elif cells > MAX_MESH_CELLS and any(m.isChecked() for m in self._meshes.values()):
                problem = label(*_ERRORS[RunErrorCode.MESH_LIMIT])
        if self._datasets[ORTHOPHOTO.dataset_id].isChecked():
            count = pixels(self._photo_resolution.currentData(), 1)
            megabytes += count * 3 / 1_000_000
            parts.append(label(f"orthophoto {millions(count)} million pixels",
                               f"Orthofoto {millions(count)} Mio. Pixel"))
            if count > MAX_PIXELS:
                problem = label(*_ERRORS[RunErrorCode.ORTHOPHOTO_LIMIT])
        if self._sun.isChecked():
            step = self._sun_resolution.currentData()
            width = ceil((xmax - xmin + 2 * SUN_BUFFER_M) / step) + 3
            height = ceil((ymax - ymin + 2 * SUN_BUFFER_M) / step) + 3
            cells = width * height
            mountains = (2 * HORIZON_RADIUS_M // HORIZON_RESOLUTION_M) ** 2
            megabytes += (2 * cells + mountains) * 4 / 1_000_000
            parts.append(label(f"sun data 2 × {millions(cells)} million cells",
                               f"Sonnendaten 2 × {millions(cells)} Mio. Zellen"))
            if cells > MAX_PIXELS or max(width, height) > 4096:
                problem = label("Too large: choose a coarser sun data resolution.",
                                "Zu groß: Wählen Sie eine gröbere Auflösung der Sonnendaten.")
        if not parts:
            return "", problem
        size = max(1, round(megabytes))
        text = ", ".join(parts) + label(f"; about {size} MB of raster data.",
                                        f"; etwa {size} MB Rasterdaten.")
        return label("Expected: ", "Erwartet: ") + text, problem

    def _input_changed(self, *_args) -> None:
        if self._busy:
            return
        label = self._label
        estimate, too_large = self._raster_size()
        self._estimate.setText(estimate)
        self._estimate.setVisible(bool(estimate))
        if self._study_area is None:
            hint = label("First choose your area in step 1.",
                         "Legen Sie zuerst in Schritt 1 ein Gebiet fest.")
        elif not self._sun.isChecked() and not any(
            option.isChecked() for option in self._datasets.values()
        ):
            hint = label("Choose your data in step 2.", "Wählen Sie in Schritt 2 Ihre Daten.")
        elif (
            any(option.isChecked() for option in self._choices.values())
            and not self._datasets[TERRAIN.dataset_id].isChecked()
        ):
            hint = label("Terrain analyses require the terrain model.",
                         "Für Geländeanalysen wird das Geländemodell benötigt.")
        elif self._figure.isChecked() and not self._datasets[BUILDINGS.dataset_id].isChecked():
            hint = label("Figure-ground requires buildings.", "Für den Schwarzplan werden Gebäude benötigt.")
        elif self._heights.isChecked() and not all(
            self._datasets[spec.dataset_id].isChecked()
            for spec in (TERRAIN, SURFACE, BUILDINGS)
        ):
            hint = label("Building heights require buildings, terrain and surface model.",
                         "Gebäudehöhen brauchen Gebäude, Gelände- und Oberflächenmodell.")
        elif self._heights.isChecked() and self._terrain_resolution.currentData() > 1:
            hint = label(*_ERRORS[RunErrorCode.HEIGHT_RESOLUTION])
        elif (
            any(option.isChecked() for option in self._meshes.values())
            and not self._datasets[TERRAIN.dataset_id].isChecked()
        ):
            hint = label("3D terrain requires the terrain model.",
                         "Für 3D-Gelände wird das Geländemodell benötigt.")
        elif self._dxf.isChecked() and not (
            self._choices[TerrainAnalysis.CONTOURS].isChecked()
            or any(self._datasets[spec.dataset_id].isChecked() for spec in VECTOR_DATASETS)
        ):
            hint = label("DXF requires contours or a vector dataset.",
                         "Für DXF werden Höhenlinien oder Vektordaten benötigt.")
        elif too_large:
            hint = too_large
        elif not Path(self._folder.filePath()).is_absolute():
            hint = label("Choose an output folder.", "Wählen Sie einen Ausgabeordner.")
        else:
            hint = ""
        self._button.setText(label("&Load data", "Daten &laden"))
        self._button.setEnabled(not hint)
        self._status.setText(hint)

    def _activate(self) -> None:
        if self._busy:
            self._controller.cancel()
        elif self._button.isEnabled() and self._study_area is not None:
            self._save_settings()
            self._controller.start(RunRequest(
                self._study_area,
                REGION_ID,
                tuple(identifier for identifier, option in self._datasets.items()
                      if option.isChecked())
                + (tuple(spec.dataset_id for spec in SUN_DATASETS)
                   if self._sun.isChecked() else ()),
                Path(self._folder.filePath()),
                analyses=tuple(kind for kind, option in self._choices.items() if option.isChecked()),
                contour_interval_m=self._interval.value(),
                figure_ground=self._figure.isChecked(),
                orthophoto_resolution_m=self._photo_resolution.currentData(),
                terrain_resolution_m=self._terrain_resolution.currentData(),
                dxf=self._dxf.isChecked(),
                mesh_formats=tuple(
                    name for name, option in self._meshes.items() if option.isChecked()
                ),
                building_heights=self._heights.isChecked(),
                plan_paper=self._plan.currentData(),
                sun_resolution_m=self._sun_resolution.currentData(),
            ))

    def _render(self, status: RunStatus) -> None:
        label = self._label
        self._busy = status.stage in _RUNNING
        self._data.setEnabled(not self._busy)
        self.busy_changed.emit(self._busy)
        self._progress.setVisible(self._busy)
        self._status.setToolTip(str(status.output) if status.output else "")
        if self._busy:
            self._button.setText(label("&Cancel", "&Abbrechen"))
            self._button.setEnabled(status.stage != RunStage.CANCELING)
            self._status.setText(self._dataset_message(status.dataset_id, label(*_RUNNING[status.stage])))
            self._progress.setRange(0, 0 if status.progress is None else 100)
            if status.progress is not None:
                self._progress.setValue(status.progress)
            return

        self._input_changed()
        if status.stage == RunStage.FAILED:
            message = self._dataset_message(status.dataset_id, label(
                *_ERRORS.get(status.error, _ERRORS[RunErrorCode.UNEXPECTED])
            ))
        elif status.stage == RunStage.CANCELED:
            message = label("Run canceled.", "Verarbeitung abgebrochen.")
        elif status.stage == RunStage.PARTIAL:
            message = label(
                "Layers added. At least one raster contains data gaps.",
                "Layer hinzugefügt. Mindestens ein Raster enthält Datenlücken.",
            )
        elif status.from_cache:
            message = label("Layers loaded from cache.", "Layer aus dem Cache geladen.")
        else:
            message = label("Layers added to the project.", "Layer zum Projekt hinzugefügt.")
        if status.coverage_unknown:
            message += "\n" + label(
                "The service does not say whether the vector data is complete here.",
                "Ob die Vektordaten hier vollständig sind, meldet der Dienst nicht.",
            )
        if status.output is not None:
            message += "\n" + str(Path(status.output.parent.name) / status.output.name)
        if status.stage in (RunStage.COMPLETE, RunStage.PARTIAL) and self._sun.isChecked():
            message += "\n" + label("Next: step 3, Sun.", "Weiter mit Schritt 3, Sonne.")
        self._status.setText(message)

    def _dataset_message(self, identifier: str | None, message: str) -> str:
        if identifier in _DATASET_LABELS:
            return f"{self._label(*_DATASET_LABELS[identifier])} · {message}"
        return message

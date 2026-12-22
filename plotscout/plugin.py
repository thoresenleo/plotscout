# SPDX-License-Identifier: GPL-3.0-or-later
"""Connect the PlotScout dock to the QGIS desktop lifecycle."""

from pathlib import Path

from qgis.core import QgsApplication, QgsProject
from qgis.gui import QgisInterface
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from .aoi import study_area_from_selection
from .ui.dock import PlotScoutDock
from .workflow.run import RunController


class PlotScoutPlugin:
    def __init__(self, iface: QgisInterface) -> None:
        self.iface = iface
        self.action: QAction | None = None
        self.dock: PlotScoutDock | None = None
        self.controller: RunController | None = None

    def initGui(self) -> None:
        main_window = self.iface.mainWindow()
        icon = QIcon(str(Path(__file__).with_name("icon.svg")))
        self.action = QAction(icon, "PlotScout", main_window)
        self.action.setObjectName("PlotScoutAction")
        self.action.triggered.connect(self.show_dock)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("PlotScout", self.action)

    def show_dock(self) -> None:
        if self.dock is None:
            project = QgsProject.instance()
            cache = Path(QgsApplication.qgisSettingsDirPath()) / "plotscout" / "terrain-cache"
            self.controller = RunController(project, cache, self.iface.mainWindow())
            self.dock = PlotScoutDock(
                self.iface.mainWindow(),
                validate_study_area=lambda layer: study_area_from_selection(
                    layer, project.transformContext()
                ),
                run_controller=self.controller,
                map_canvas=self.iface.mapCanvas(),
            )
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        self.dock.show()
        self.dock.raise_()

    def unload(self) -> None:
        if self.controller is not None:
            self.controller.shutdown()
            self.controller = None
        if self.action is not None:
            self.iface.removeToolBarIcon(self.action)
            self.iface.removePluginMenu("PlotScout", self.action)
            self.action.triggered.disconnect(self.show_dock)
            self.action.deleteLater()
            self.action = None
        if self.dock is not None:
            self.dock.dispose_map_tool()
            self.dock.close()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None

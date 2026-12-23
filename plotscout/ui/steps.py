# SPDX-License-Identifier: GPL-3.0-or-later
"""The five steps of the dock, foldable sections and local calculations."""

from collections.abc import Callable
from dataclasses import dataclass

from qgis.PyQt.QtCore import QLocale, QObject, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QFrame, QLabel, QProgressBar, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

from ..contracts import RunErrorCode
from ..workflow.compute import ComputeJob

Label = Callable[[str, str], str]

_ERRORS = {
    RunErrorCode.MISSING_DATA: (
        "Files of the loaded data are missing. Load the data again in step 2.",
        "Dateien der geladenen Daten fehlen. Laden Sie die Daten in Schritt 2 neu.",
    ),
    RunErrorCode.OUTSIDE_DATA: (
        "The design lies outside the loaded data or too close to its edge. "
        "Load data for an area that surrounds the design.",
        "Der Entwurf liegt außerhalb der geladenen Daten oder zu nah am Rand. "
        "Laden Sie Daten für ein Gebiet, das den Entwurf umgibt.",
    ),
    RunErrorCode.INVALID_RASTER: (
        "A raster file is damaged or has the wrong format. Load the data again in step 2.",
        "Eine Rasterdatei ist beschädigt oder hat das falsche Format. "
        "Laden Sie die Daten in Schritt 2 neu.",
    ),
    RunErrorCode.NO_COVERAGE: (
        "The data contains no elevations for this area.",
        "Die Daten enthalten für dieses Gebiet keine Höhen.",
    ),
    RunErrorCode.OUTPUT: (
        "The result could not be written. Check the output folder and free disk space.",
        "Das Ergebnis konnte nicht gespeichert werden. "
        "Prüfen Sie den Ausgabeordner und den freien Speicherplatz.",
    ),
    RunErrorCode.REQUEST_LIMIT: (
        "Not enough memory. Use a smaller area or a coarser resolution.",
        "Zu wenig Arbeitsspeicher. Wählen Sie ein kleineres Gebiet oder eine "
        "gröbere Auflösung.",
    ),
    RunErrorCode.UNEXPECTED: (
        "The calculation failed. See the PlotScout message log.",
        "Die Berechnung ist fehlgeschlagen. Prüfen Sie das PlotScout-Protokoll.",
    ),
}


def note(text: str = "", *, name: str = "", muted: bool = False) -> QLabel:
    """A wrapping plain text label."""
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    if name:
        widget.setObjectName(name)
    if muted:
        widget.setProperty("muted", True)
    return widget


def primary(button: QPushButton) -> QPushButton:
    button.setProperty("primary", True)
    return button


class Section(QWidget):
    """Options that stay folded away until they are needed."""

    def __init__(self, title: str, name: str) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.header = QToolButton()
        self.header.setObjectName(name)
        self.header.setText(title)
        self.header.setProperty("section", True)
        self.header.setCheckable(True)
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.header.setArrowType(Qt.ArrowType.RightArrow)
        self.header.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.body = QWidget()
        self.content = QVBoxLayout(self.body)
        self.content.setContentsMargins(8, 0, 0, 4)
        self.body.hide()
        layout.addWidget(self.header)
        layout.addWidget(self.body)
        self.header.toggled.connect(self.set_expanded)

    def set_expanded(self, expanded: bool) -> None:
        self.header.setChecked(expanded)
        self.header.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.body.setVisible(expanded)


class Steps(QWidget):
    """Numbered steps of which exactly one is open."""

    changed = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(9, 0, 9, 9)
        self._layout.setSpacing(0)
        self._steps: dict[str, tuple[QPushButton, QWidget, str]] = {}
        self._done: set[str] = set()
        self.current = ""

    def add(self, key: str, title: str) -> QVBoxLayout:
        header = QPushButton()
        header.setObjectName(f"PlotScoutStep_{key}")
        header.setProperty("step", True)
        header.setCheckable(True)
        header.clicked.connect(lambda _checked=False, k=key: self.open(k))
        body = QWidget()
        body.setObjectName(f"PlotScoutPage_{key}")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 2, 0, 12)
        layout.setSpacing(6)
        self._layout.addWidget(header)
        self._layout.addWidget(body)
        body.hide()
        self._steps[key] = (header, body, title)
        self._caption(key)
        return layout

    def finish(self) -> None:
        self._layout.addStretch()

    def open(self, key: str) -> None:
        for name, (header, body, _) in self._steps.items():
            header.setChecked(name == key)
            body.setVisible(name == key)
        self.current = key
        self.changed.emit(key)

    def set_done(self, key: str, done: bool) -> None:
        if done:
            self._done.add(key)
        else:
            self._done.discard(key)
        self._caption(key)

    def _caption(self, key: str) -> None:
        header, _, title = self._steps[key]
        number = list(self._steps).index(key) + 1
        header.setText(f"{number}   {title}" + ("   ✓" if key in self._done else ""))


class Calculations(QFrame):
    """One local calculation at a time, with shared progress and cancel button."""

    busy_changed = pyqtSignal(bool)

    def __init__(self, job: ComputeJob, label: Label) -> None:
        super().__init__()
        self.job = job
        self._label = label
        self._report: Callable[[object, str], None] | None = None
        self.setProperty("footer", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 6, 9, 9)
        self._status = note(label("Calculating…", "Berechnung läuft …"),
                            name="PlotScoutCalcStatus")
        self._progress = QProgressBar()
        self._progress.setAccessibleName(label("Calculation progress", "Berechnungsfortschritt"))
        self._progress.setRange(0, 100)
        self._cancel = QPushButton(label("&Cancel", "&Abbrechen"))
        self._cancel.setObjectName("PlotScoutCalcCancel")
        for widget in (self._status, self._progress, self._cancel):
            layout.addWidget(widget)
        self.hide()
        self._cancel.clicked.connect(self._request_cancel)
        job.progress.connect(self._progress.setValue)
        job.finished.connect(self._finished)

    @property
    def busy(self) -> bool:
        return self.job.busy

    def run(
        self, function, publish: Callable[[object], None] | None,
        report: Callable[[object, str], None],
    ) -> bool:
        """report gets the result, or None with a message for the user."""
        if not self.job.start(function, publish):
            return False
        self._report = report
        self._status.setText(self._label("Calculating…", "Berechnung läuft …"))
        self._progress.setValue(0)
        self._cancel.setEnabled(True)
        self.show()
        self.busy_changed.emit(True)
        return True

    def _request_cancel(self) -> None:
        self._cancel.setEnabled(False)
        self._status.setText(self._label("Canceling…", "Abbruch läuft …"))
        self.job.cancel()

    def _finished(self, result: object, error: RunErrorCode | None) -> None:
        self.hide()
        report, self._report = self._report, None
        self.busy_changed.emit(False)
        if report is None:
            return
        if error is not None:
            report(None, self._label(*_ERRORS.get(error, _ERRORS[RunErrorCode.UNEXPECTED])))
        elif result is None:
            report(None, self._label("Calculation canceled.", "Berechnung abgebrochen."))
        else:
            report(result, "")


@dataclass
class StepContext:
    """What the sun, building and export steps share."""

    label: Label
    locale: QLocale
    calculations: Calculations
    owner: QObject

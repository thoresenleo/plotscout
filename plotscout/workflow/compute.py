# SPDX-License-Identifier: GPL-3.0-or-later
"""Run one cancellable local calculation at a time in a QGIS task."""

from collections.abc import Callable
from threading import Event

from qgis.core import Qgis, QgsApplication, QgsMessageLog, QgsProject, QgsTask
from qgis.PyQt.QtCore import QObject, pyqtSignal

from ..contracts import RunError, RunErrorCode

Function = Callable[[Callable[[], bool], Callable[[float], None]], object]


class ComputeJob(QObject):
    """The function gets canceled() and progress(percent) and returns a result.

    finished reports (result, error). Both are None after a cancellation.
    """

    started = pyqtSignal()
    progress = pyqtSignal(int)
    finished = pyqtSignal(object, object)

    def __init__(self, project: QgsProject, parent: QObject) -> None:
        super().__init__(parent)
        self._project = project
        self._task: QgsTask | None = None
        self._canceled = Event()
        self._publish: Callable[[object], None] | None = None
        self._closed = False
        project.cleared.connect(self.cancel)

    @property
    def busy(self) -> bool:
        return self._task is not None

    def start(self, function: Function, publish: Callable[[object], None] | None = None) -> bool:
        """publish runs on the main thread for a successful result."""
        if self._closed or self._task is not None:
            return False
        canceled = self._canceled = Event()
        self._publish = publish

        def run(task):
            def stop() -> bool:
                return canceled.is_set() or task.isCanceled()

            return function(stop, task.setProgress)

        task = self._task = QgsTask.fromFunction(
            "PlotScout calculation", run,
            on_finished=lambda error, result=None: self._done(task, canceled, error, result),
            flags=QgsTask.CanCancel,
        )
        task.progressChanged.connect(lambda value: self._report(task, value))
        QgsApplication.taskManager().addTask(task)
        self.started.emit()
        return True

    def _report(self, task: QgsTask, value: float) -> None:
        if self._task is task and not self._closed:
            self.progress.emit(int(value))

    def _done(self, task: QgsTask, canceled: Event, error, result) -> None:
        if self._task is not task:
            return
        self._task = None
        publish, self._publish = self._publish, None
        if self._closed:
            self.deleteLater()
            return
        code = None
        if canceled.is_set() or task.isCanceled():
            result = None
        elif error is not None:
            result = None
            if isinstance(error, RunError):
                code = error.code
            elif isinstance(error, MemoryError):
                code = RunErrorCode.REQUEST_LIMIT
            else:
                code = RunErrorCode.UNEXPECTED
            QgsMessageLog.logMessage(
                f"calculation code={code.value} type={type(error).__name__}",
                "PlotScout", Qgis.MessageLevel.Warning,
            )
        elif result is not None and publish is not None:
            try:
                publish(result)
            except RunError as failure:
                result, code = None, failure.code
            except Exception as failure:
                result, code = None, RunErrorCode.UNEXPECTED
                QgsMessageLog.logMessage(
                    f"calculation code={code.value} type={type(failure).__name__}",
                    "PlotScout", Qgis.MessageLevel.Warning,
                )
        self.finished.emit(result, code)

    def cancel(self) -> None:
        if self._task is not None:
            self._canceled.set()
            self._task.cancel()

    def shutdown(self) -> None:
        self._closed = True
        self._project.cleared.disconnect(self.cancel)
        if self._task is None:
            self.deleteLater()
        else:
            self._canceled.set()
            self._task.cancel()

# SPDX-License-Identifier: GPL-3.0-or-later
"""Stream one bounded request through the QGIS network manager."""

from pathlib import Path

from qgis.core import QgsNetworkAccessManager
from qgis.PyQt.QtCore import QObject, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest

from ..contracts import RunErrorCode
from ..providers.tirol import MAX_BYTES, REQUEST_TIMEOUT_MS


class Download(QObject):
    progress = pyqtSignal(int)
    finished = pyqtSignal(object)

    def __init__(
        self, url: str, target: Path, parent: QObject,
        *, timeout_ms: int = REQUEST_TIMEOUT_MS, max_bytes: int = MAX_BYTES,
        accept: bytes = b"image/tiff, application/octet-stream",
    ) -> None:
        super().__init__(parent)
        self._url = url
        self._target = target
        self._timeout_ms = timeout_ms
        self._max_bytes = max_bytes
        self._accept = accept
        self._output = None
        self._reply = None
        self._received = 0
        self._error = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timeout)

    def start(self) -> None:
        try:
            self._output = self._target.open("xb")
        except OSError:
            self.finished.emit(RunErrorCode.OUTPUT)
            return
        request = QNetworkRequest(QUrl(self._url))
        request.setAttribute(
            QNetworkRequest.RedirectPolicyAttribute,
            QNetworkRequest.SameOriginRedirectPolicy,
        )
        request.setAttribute(
            QNetworkRequest.CacheLoadControlAttribute, QNetworkRequest.AlwaysNetwork
        )
        request.setAttribute(QNetworkRequest.CacheSaveControlAttribute, False)
        request.setRawHeader(b"Accept", self._accept)
        self._reply = QgsNetworkAccessManager.instance().get(request)
        self._reply.setReadBufferSize(64 * 1024)
        self._reply.readyRead.connect(self._drain)
        self._reply.downloadProgress.connect(self._progress)
        self._reply.finished.connect(self._finish)
        self._timer.start(self._timeout_ms)
        if self._reply.isFinished():
            self._finish()

    def cancel(self) -> None:
        self._abort(RunErrorCode.NETWORK)

    def _timeout(self) -> None:
        self._abort(RunErrorCode.TIMEOUT)

    def _abort(self, error: RunErrorCode) -> None:
        if self._reply is not None and self._error is None:
            self._error = error
            self._reply.abort()

    def _progress(self, received: int, total: int) -> None:
        if total > self._max_bytes:
            self._abort(RunErrorCode.TRANSFER_LIMIT)
        elif self._error is None:
            self.progress.emit(min(100, 100 * received // total) if total > 0 else -1)

    def _drain(self) -> None:
        reply = self._reply
        while reply is not None and self._error is None and reply.bytesAvailable():
            chunk = reply.read(64 * 1024)
            if not chunk:
                return
            self._received += len(chunk)
            if self._received > self._max_bytes:
                self._abort(RunErrorCode.TRANSFER_LIMIT)
                return
            try:
                self._output.write(chunk)
            except OSError:
                self._abort(RunErrorCode.OUTPUT)

    def _finish(self) -> None:
        reply = self._reply
        if reply is None:
            return
        self._timer.stop()
        if self._error is None:
            status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
            if reply.error() == QNetworkReply.TimeoutError:
                self._error = RunErrorCode.TIMEOUT
            elif status is not None and status != 200:
                self._error = RunErrorCode.SERVICE_RESPONSE
            elif reply.error() != QNetworkReply.NoError:
                self._error = RunErrorCode.NETWORK
            else:
                self._drain()
        if self._reply is None:
            return
        self._reply = None
        try:
            self._output.close()
        except OSError:
            self._error = self._error or RunErrorCode.OUTPUT
        self._output = None
        reply.deleteLater()
        self.finished.emit(self._error)

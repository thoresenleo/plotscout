# SPDX-License-Identifier: GPL-3.0-or-later
"""Fetch one complete, bounded snapshot from a TIRIS feature service."""

import json
from pathlib import Path
from time import monotonic

from qgis.PyQt.QtCore import QObject, pyqtSignal

from ..contracts import RunError, RunErrorCode
from ..providers.tirol import (
    FEATURE_MAX_BYTES,
    FEATURE_MAX_COUNT,
    FEATURE_PAGE_SIZE,
    FEATURE_TIMEOUT_MS,
    REQUEST_TIMEOUT_MS,
    FeatureQuery,
)
from .download import Download


class FeatureDownload(QObject):
    progress = pyqtSignal(int)
    finished = pyqtSignal(object)

    def __init__(self, query: FeatureQuery, target: Path, parent: QObject) -> None:
        super().__init__(parent)
        self._query = query
        self._target = target
        self._page = target.with_suffix(".page.json")
        self._deadline = 0.0
        self._bytes = 0
        self._ids: list[int] | None = None
        self._features: list[dict] = []
        self._current: Download | None = None
        self._canceled = False

    def start(self) -> None:
        self._deadline = monotonic() + FEATURE_TIMEOUT_MS / 1000
        self._request(self._query.url, 512 * 1024)

    def cancel(self) -> None:
        self._canceled = True
        if self._current is not None:
            self._current.cancel()

    def _request(self, url: str, max_bytes: int) -> None:
        if self._canceled:
            self.finished.emit(RunErrorCode.NETWORK)
            return
        remaining_ms = int((self._deadline - monotonic()) * 1000)
        remaining_bytes = min(max_bytes, FEATURE_MAX_BYTES - self._bytes)
        if remaining_ms <= 0 or remaining_bytes <= 0:
            error = RunErrorCode.TIMEOUT if remaining_ms <= 0 else RunErrorCode.TRANSFER_LIMIT
            self.finished.emit(error)
            return
        download = self._current = Download(
            url, self._page, self, timeout_ms=min(remaining_ms, REQUEST_TIMEOUT_MS),
            max_bytes=remaining_bytes, accept=b"application/geo+json, application/json",
        )
        download.finished.connect(self._received)
        download.start()

    def _received(self, error: RunErrorCode | None) -> None:
        self._current.deleteLater()
        self._current = None
        if error is not None:
            self.finished.emit(error)
            return
        try:
            payload = self._page.read_bytes()
            self._page.unlink()
            self._bytes += len(payload)
            document = json.loads(payload)
            if not isinstance(document, dict) or "error" in document:
                raise RunError(RunErrorCode.SERVICE_RESPONSE)
            if self._ids is None:
                self._ids = _expected_ids(document)
            else:
                expected = self._ids[len(self._features):len(self._features) + FEATURE_PAGE_SIZE]
                self._features.extend(_page_features(document, expected))
        except (ValueError, OSError):
            self.finished.emit(RunErrorCode.INVALID_FEATURES)
            return
        except RunError as failure:
            self.finished.emit(failure.code)
            return

        received, total = len(self._features), len(self._ids)
        if received < total:
            self.progress.emit(100 * received // total)
            ids = self._ids[received:received + FEATURE_PAGE_SIZE]
            self._request(self._query.page_url(ids), min(4 * 1024 * 1024, FEATURE_MAX_BYTES))
        else:
            try:
                self._target.write_text(
                    json.dumps({"type": "FeatureCollection", "features": self._features},
                               ensure_ascii=False, separators=(",", ":"), allow_nan=False),
                    encoding="utf-8",
                )
            except OSError:
                self.finished.emit(RunErrorCode.OUTPUT)
                return
            except ValueError:
                self.finished.emit(RunErrorCode.INVALID_FEATURES)
                return
            self.finished.emit(None)


def _expected_ids(document: dict) -> list[int]:
    ids = document.get("objectIds")
    if (
        document.get("objectIdFieldName") != "OBJECTID"
        or document.get("exceededTransferLimit")
        or not isinstance(ids, list)
        or any(type(value) is not int or value <= 0 for value in ids)
        or len(set(ids)) != len(ids)
    ):
        raise RunError(RunErrorCode.INVALID_FEATURES)
    if len(ids) > FEATURE_MAX_COUNT:
        raise RunError(RunErrorCode.FEATURE_LIMIT)
    return sorted(ids)


def _page_features(document: dict, expected: list[int]) -> list[dict]:
    features = document.get("features")
    crs = document.get("crs")
    if (
        document.get("type") != "FeatureCollection"
        or document.get("exceededTransferLimit")
        or not isinstance(features, list)
        or len(features) != len(expected)
        or (crs is not None and crs != {"type": "name", "properties": {"name": "EPSG:4326"}})
    ):
        raise RunError(RunErrorCode.INVALID_FEATURES)
    ids = []
    for feature in features:
        if (
            not isinstance(feature, dict) or feature.get("type") != "Feature"
            or not isinstance(feature.get("geometry"), dict)
            or not isinstance(feature.get("properties"), dict)
            or type(feature["properties"].get("OBJECTID")) is not int
        ):
            raise RunError(RunErrorCode.INVALID_FEATURES)
        ids.append(feature["properties"]["OBJECTID"])
    if sorted(ids) != expected:
        raise RunError(RunErrorCode.INVALID_FEATURES)
    return features

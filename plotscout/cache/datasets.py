# SPDX-License-Identifier: GPL-3.0-or-later
"""Expiring, size-bounded cache of validated TIRIS downloads."""

from hashlib import sha256
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from time import time

MAX_CACHE_BYTES = 128 * 1024 * 1024
MAX_AGE_SECONDS = 7 * 24 * 60 * 60


class DatasetCache:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def path(self, url: str, suffix: str = ".tif") -> Path:
        key = sha256(url.encode("utf-8")).hexdigest()
        return self.directory / f"v1-{key}{suffix}"

    def lookup(self, url: str, suffix: str = ".tif") -> Path | None:
        path = self.path(url, suffix)
        try:
            if time() - path.stat().st_mtime < MAX_AGE_SECONDS:
                return path
        except FileNotFoundError:
            return None
        path.unlink(missing_ok=True)
        return None

    def store(self, url: str, source: Path, suffix: str = ".tif") -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.directory) as staging:
            target = Path(staging) / f"source{suffix}"
            copy2(source, target)
            target.replace(self.path(url, suffix))
        self.prune()

    def prune(self) -> None:
        entries = []
        for path in self.directory.glob("v1-*"):
            if path.suffix not in (".tif", ".geojson"):
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            entries.append((stat.st_mtime, path, stat.st_size))

        used = 0
        now = time()
        for modified, path, size in sorted(entries, reverse=True):
            if now - modified >= MAX_AGE_SECONDS or used + size > MAX_CACHE_BYTES:
                path.unlink(missing_ok=True)
            else:
                used += size

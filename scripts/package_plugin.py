# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a deterministic, installable QGIS plugin archive."""

from argparse import ArgumentParser
from configparser import ConfigParser
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "plotscout"


def build(output_directory: Path) -> Path:
    plugin = ROOT / PACKAGE
    metadata = ConfigParser()
    metadata.read(plugin / "metadata.txt", encoding="utf-8")
    version = metadata["general"]["version"]
    output_directory.mkdir(parents=True, exist_ok=True)
    archive_path = output_directory / f"{PACKAGE}-{version}.zip"

    files = {
        f"{PACKAGE}/{path.relative_to(plugin).as_posix()}": path
        for path in plugin.rglob("*.py")
        if all(not part.startswith(".") for part in path.relative_to(plugin).parts)
    }
    for name in ("metadata.txt", "icon.svg"):
        files[f"{PACKAGE}/{name}"] = plugin / name
    for path in (plugin / "ui" / "icons").glob("*.svg"):
        files[f"{PACKAGE}/ui/icons/{path.name}"] = path
    for name in (
        "AGENTS.md",
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        "LICENSE",
        "README.md",
        "ROADMAP.md",
        "SECURITY.md",
        "docs/architecture.md",
        "docs/data-sources.md",
        "docs/kurzanleitung.md",
        "docs/releasing.md",
        "docs/testing.md",
    ):
        files[f"{PACKAGE}/{name}"] = ROOT / name

    with ZipFile(archive_path, "w") as archive:
        for name, path in sorted(files.items()):
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            contents = path.read_text(encoding="utf-8").encode("utf-8")
            archive.writestr(entry, contents, compress_type=ZIP_STORED)
    return archive_path


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    print(build(parser.parse_args().output))

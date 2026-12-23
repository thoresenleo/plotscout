# SPDX-License-Identifier: GPL-3.0-or-later
"""Install and exercise the built plugin in isolated QGIS Desktop profiles."""

import os
import subprocess
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from package_plugin import ROOT, build


def smoke(
    qgis_executable: Path, archive: Path | None = None, *, live_terrain: bool = False
) -> None:
    with TemporaryDirectory(prefix="plotscout-smoke-") as directory:
        workspace = Path(directory)
        if archive is None:
            archive = build(workspace)
        for language in ("en", "de"):
            report = workspace / f"{language}.txt"
            environment = os.environ.copy()
            environment.pop("QGIS_PLUGINPATH", None)
            if os.name == "nt":
                # Offscreen Qt finds no fonts by itself and then measures far too wide.
                environment.setdefault(
                    "QT_QPA_FONTDIR", os.path.join(os.environ["WINDIR"], "Fonts")
                )
            environment.update(
                QT_QPA_PLATFORM="offscreen",
                PLOTSCOUT_TEST_ARCHIVE=str(archive),
                PLOTSCOUT_TEST_LANGUAGE=language,
                PLOTSCOUT_TEST_REPORT=str(report),
                PLOTSCOUT_TEST_LIVE_TERRAIN="1" if live_terrain else "0",
            )
            # A native crash handler can inherit the child's handles on Windows.
            with TemporaryFile() as log:
                result = subprocess.run(
                    [
                        str(qgis_executable),
                        "--profiles-path", str(workspace),
                        "--profile", language,
                        "--lang", language,
                        "--noplugins",
                        "--noversioncheck",
                        "--code", str(ROOT / "tests" / "qgis_load_plugin.py"),
                    ],
                    cwd=workspace,
                    env=environment,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=90 if live_terrain else 60,
                    check=False,
                )
                outcome = report.read_text(encoding="utf-8") if report.exists() else ""
                if result.returncode or not outcome.startswith("PASS "):
                    log.seek(0)
                    raise RuntimeError(
                        f"QGIS smoke test ({language}) exited with {result.returncode}\n"
                        f"{outcome}\n{log.read().decode('utf-8', errors='replace')}"
                    )
            print(f"{outcome} ({language})", flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("qgis", type=Path, help="Path to the QGIS Desktop executable")
    parser.add_argument(
        "--archive", type=Path, help="Use an existing ZIP instead of building one"
    )
    parser.add_argument(
        "--live-tiris", "--live-terrain", dest="live_terrain", action="store_true",
        help="Request a small public sample from each TIRIS dataset",
    )
    args = parser.parse_args()
    archive = args.archive.resolve() if args.archive is not None else None
    if archive is not None and not archive.is_file():
        parser.error(f"Archive does not exist: {archive}")
    smoke(args.qgis.resolve(strict=True), archive, live_terrain=args.live_terrain)

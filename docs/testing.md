# Testing

## Offline checks

Run from the repository root with Python 3.12 or later.

```sh
python -m unittest discover -s tests -v
python scripts/package_plugin.py
```

The GitHub workflow is configured to run packaging checks on Windows and Linux with read-only permissions. It checks structure, bundled Python syntax, metadata version, release notes and reproducibility. ZIPs stay in the runner workspace. PyQGIS tests require a separate QGIS installation.

Run the GIS and dock tests with QGIS Python. They use synthetic data and skip when PyQGIS is absent.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
& 'C:/Program Files/QGIS 3.44.14/bin/python-qgis-ltr.bat' -m unittest discover -s tests -v
```

On Windows, the UI tests point offscreen Qt to the system fonts (`tests/ui/__init__.py`); without fonts it measures far too wide. The sun position is tested against published reference values, shadows against geometry with known lengths, and the design, scene and dock steps against synthetic grids.

## QGIS Desktop smoke test

Use the QGIS runtime for plugin tests. The system Python used for packaging may not import PyQGIS because the standalone Windows installer includes its own Python, Qt, GDAL and providers. The test starts QGIS Desktop offscreen with separate temporary profiles, installs the ZIP through the plugin manager and checks that Python loads PlotScout from the profile. It exercises the toolbar, translated dock, keyboard selection, invalid geometry and retry, layer removal, close/reopen and unload/reload. The time limit is 60 seconds per language.

M5 passed on Windows 11 (build 26300) with QGIS 3.44.14 Solothurn, Python 3.12.14, Qt 5.15.13 and GDAL 3.13.3. All 39 automated checks passed. Both Desktop profiles installed the RC ZIP and verified the four live sources and all eight outputs. The run rendered the orthophoto and figure-ground, checked source metadata, edited a building attribute and reopened the saved QGIS project. The performance sample uses a 50 m radius in Innsbruck. The local validation record contains the uncached and cached timings for the exact ZIP.

On Windows, adapt the QGIS install path to your version.

```powershell
$qgisInstall = 'C:/Program Files/QGIS 3.44.14'
& "$qgisInstall/bin/python-qgis-ltr.bat" scripts/smoke_qgis.py `
  "$qgisInstall/bin/qgis-ltr-bin.exe" `
  --archive 'dist/plotscout-0.1.0.zip' --live-tiris
```

Use the ZIP path printed by the builder for the current version. Omit `--archive` to build a temporary ZIP for a development smoke test. See [Release engineering](releasing.md) for the candidate checklist.

If QGIS is missing, install [QGIS 3.44 LTR](https://qgis.org/resources/installation-guide/) and run the test from its Python environment. For a manual check, install the ZIP in an isolated profile, open PlotScout from the toolbar, close and reopen the dock, then disable and re-enable the plugin. Repeat after changing the QGIS language and restarting.

The workflow tests use a loopback fixture server for terrain derivatives, orthophoto masking, multipart and empty vector results, incomplete vector pages, error responses, timeout, cancellation and offline cache reuse. They also verify that attribution, editability and layer styles survive project reopen.

Desktop smoke tests check all three study area methods, map-tool restoration and the 320-pixel dock. A loopback server checks keyboard cancellation during a stalled transfer, localized service errors and restoration of the run controls. With `--live-tiris`, the next run requests one small public Innsbruck sample per language and verifies all sources, outputs and cache reuse. The launcher allows 90 seconds per language with live traffic.

Repeat the offline Desktop check with `QT_SCALE_FACTOR=2` for the 200% scale check. Clear the variable before returning to the standard run. Manual screen reader testing, maximum-size live requests and Desktop checks on Linux and macOS remain unverified.

### Linux and macOS

Neither platform has been run yet. With Docker on an x86-64 host, the following command should run both suites in the official QGIS image. Treat it as unverified until a result is recorded here.

```sh
docker run --rm -v "$PWD":/src -w /src -e QT_QPA_PLATFORM=offscreen qgis/qgis:3.44.14-noble \
  sh -c 'python3 -m unittest discover -s tests -v && python3 scripts/smoke_qgis.py /usr/bin/qgis'
```

To test a release candidate, add `--archive` with the checked ZIP. On macOS, run the same two steps with the Python interpreter inside the QGIS application bundle and pass the bundle's QGIS executable to the smoke script. An offscreen run does not cover native window rendering, system scaling or screen readers.

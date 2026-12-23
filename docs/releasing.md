# Release engineering

## Repository structure

| Path | Purpose |
|---|---|
| `plotscout/` | Installable QGIS Python package. `metadata.txt` is the release version source. |
| `tests/` | Synthetic study-area and dock tests, archive checks and a QGIS Desktop smoke test. |
| `scripts/` | Deterministic ZIP builder and isolated Desktop smoke launcher. |
| `docs/` | Architecture, provider evidence, validation and release instructions. |
| `.github/` | Issue forms, build-only CI and the release and catalog text drafts (`.github/release-drafts.md`, not packaged). |
| Repository root | User entry point, GPL license, contribution and security policies, changelog, roadmap and contributor instructions. |
| `dist/` | Ignored directory for locally built ZIPs. |

## Assemble a local candidate

1. Select the reviewed Git commit. During release preparation, update `version` and `changelog` in `plotscout/metadata.txt` and the matching entry in [CHANGELOG.md](../CHANGELOG.md). Mark prereleases with `experimental=True`. Keep QGIS version bounds backed by test results.
2. From a clean checkout of that commit, run `python -m unittest discover -s tests -v` and `python scripts/package_plugin.py`. The latter prints the ZIP path. The file order, timestamps, permissions and text line endings are normalized for reproducibility.
3. Use the QGIS runtime to run the [PyQGIS tests and Desktop smoke](testing.md). Pass the exact ZIP path to the smoke test. Record the commit, QGIS build, operating system, test results and SHA-256 digest. Use `Get-FileHash -Algorithm SHA256` on Windows, `sha256sum` on Linux or `shasum -a 256` on macOS.
4. Retain the checked ZIP and previous candidate locally. Keep the validation record next to the ZIP in `dist/`, with its commit, size, digest and Desktop results. Use a fresh version if the contents change after distribution. Match any later Git tag to the source commit used to build the ZIP.

## M5 local release checklist

- [x] **Version and scope** — `0.1.0-rc.1` is the local MVP release candidate. Metadata, README and changelog describe the implemented workflow and preserve the QGIS 3.44 version bounds and experimental flag.
- [x] **License and source** — Bundle GPL-3.0-or-later, Python source and usage instructions. The archive contains no binaries or datasets. Check the planned source and local Git history for private artifacts or credentials. Verify the Land Tirol credit and CC BY 4.0 link in the outputs of the installed plugin. [TIRIS sources and terms](data-sources.md)
- [x] **Packaging** — Verify archive integrity, a single plugin root, matching metadata and release notes, and byte-identical builds. Build the final ZIP from the clean local source commit and record its digest separately.
- [x] **Windows Desktop** — Install the candidate in isolated QGIS 3.44.14 German and English profiles. Verify lifecycle, all three area methods, cancellation, recovery, a live Innsbruck study, cache reuse, source metadata, map rendering and editable layers after project reopen. Run the keyboard and compact-dock checks at 200% Qt scaling. [Test evidence and limitations](testing.md)
- [x] **Local CI checks** — Run the configured offline packaging commands and the full QGIS test suite locally. Hosted CI verification remains part of publication.

## M5 publication follow-up

A read-only check of the QGIS 3.44 catalog found no exact PlotScout name or plugin file match. The [data source review](data-sources.md) records related plugins. The remaining items require publication decisions or runtime coverage outside the local Windows test environment. [QGIS 3.44 plugin catalog](https://plugins.qgis.org/plugins/plugins.xml?qgis=3.44)

## 0.1.0-rc.4

`rc.4` supersedes the earlier candidates. `rc.3` renamed the plugin from OpenSite to PlotScout and added the contact address and the links for the proposed repository `https://github.com/thoresenleo/plotscout`, which resolve only after that repository exists. `rc.4` adds the rectangle study area. The commit, digest and test results are recorded in the validation file next to the ZIP.

## 0.1.0-rc.5

`rc.5` adds the base map and the selectable terrain resolution and fixes the terrain position. Do not distribute an earlier candidate.

## 0.1.0-rc.6

`rc.6` adds the DXF export.

## 0.1.0-rc.7

`rc.7` adds typed rectangles, saved study areas, OBJ and STL terrain, the surface model and building heights.

## 0.1.0

`0.1.0` adds parcels, the zoning plan, river flood zones, the PDF site plan and the icon. It keeps `experimental=True`. It is the first public release, as a GitHub pre-release.

## 0.2.0

`0.2.0` adds the five-step dock, sun and shadows, the building sketch and the 3D scene export. It keeps `experimental=True` and is published as a GitHub pre-release.

## Publication readiness checklist

- [x] **Scope and docs** — Document the tested local RC feature set, known limits and install steps. Keep the experimental flag while publication gates remain open. [Roadmap](../ROADMAP.md)
- [x] **Source and maintainers** — Confirm the public repository owner, intended history and release decision with the project owner. Recheck the catalog name before submission. Choose a maintainer contact. [QGIS publishing guidance](https://plugins.qgis.org/docs/publish) · [GitHub private reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately)
- [ ] **Catalog metadata** — Add the required `repository` link and public maintainer `email`, plus working `homepage` and `tracker` links that the approval process checks. Use the README as homepage. State the Tyrol coverage and tested platforms in `about`. Match the metadata version and changelog to the checked ZIP. The email is visible inside QGIS after installation. [Metadata reference](https://docs.qgis.org/3.44/en/docs/pyqgis_developer_cookbook/plugins/plugins.html#metadata-txt) · [Approval process](https://plugins.qgis.org/docs/approval)
- [x] **Security scan** — Each upload is scanned. Critical Bandit, detect-secrets or suspicious-file findings block the version. Flake8 findings are advisory. Run locally on the `0.1.0` ZIP: Bandit, detect-secrets and Flake8 (120 columns) report nothing. Review the version's **Security** tab after upload. [Scanning](https://plugins.qgis.org/docs/security-scanning) · [Rules](https://plugins.qgis.org/docs/security-scanning/rules)
- [ ] **Private reporting** — After the repository is public, enable **Settings → Advanced Security → Private vulnerability reporting → Enable** and check that the **Security** tab offers **Report a vulnerability**. [GitHub configuration guide](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository)
- [ ] **Provider terms** — Coordinate the Land Tirol application notification with the project owner before distribution. Confirm the final distribution location and credit. [Land Tirol terms](https://www.tirol.gv.at/data/nutzungsbedingungen/)
- [ ] **Cross-platform Desktop** — Record install, enable, reload and relevant workflow results for QGIS 3.44 LTR on Linux and macOS with both interface languages. Windows results are complete for the local candidate. [QGIS ZIP validation](https://docs.qgis.org/3.44/en/docs/pyqgis_developer_cookbook/plugins/releasing.html) · [Publishing guidance](https://plugins.qgis.org/docs/publish)
- [ ] **CI and approval** — Verify the build-only CI on the approved repository. Obtain explicit owner approval for the intended destination and exact version before creating any public repository, pushing, publishing a release or uploading a file. For catalog submission, use the authorized OSGeo account and track QGIS scanning and reviewer feedback. [QGIS approval process](https://plugins.qgis.org/docs/approval)

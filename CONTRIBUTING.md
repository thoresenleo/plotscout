# Contributing

## First change

1. Fork or clone the source repository. Run `git status --short`, then create a feature branch with `git switch -c topic/short-name`. Use a separate worktree when you work on two tasks at once.
2. Check the [roadmap](ROADMAP.md), [module ownership](docs/architecture.md) and [project instructions](AGENTS.md). For a change that crosses module boundaries or changes a shared contract, open an issue to agree on the scope first.
3. Run the offline checks from the repository root with Python 3.12 or later: `python -m unittest discover -s tests -v` and `python scripts/package_plugin.py`. PyQGIS tests skip without QGIS, so also run them with QGIS Python as described in [Testing](docs/testing.md).
4. Try the ZIP in a separate QGIS profile using the [installation instructions](README.md#install). Check both interface languages for UI changes.
5. Open a pull request with one change. State the commands you ran, the QGIS version and operating system, and what you did not verify. Update affected docs and the changelog.

Reports from QGIS 3.44 LTR on Linux and macOS are especially useful, because neither has been tested.

## Reporting issues

Use the issue forms. Include the PlotScout and QGIS versions, operating system, interface language, steps and expected result, plus the CRS and data source if relevant.

Issues and pull requests are public. Use synthetic or shareable inputs. Do not attach project files, client data, private locations or coordinates, credentials, or logs and screenshots that show user names or file paths. Report suspected security issues through the [private reporting guidance](SECURITY.md).

Contributions must be distributable under [GPL-3.0-or-later](LICENSE), with preserved notices for permitted third-party material. Release preparation is documented in [Release engineering](docs/releasing.md).

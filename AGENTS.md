# PlotScout project instructions

- Read [ROADMAP.md](ROADMAP.md) for active scope and [Architecture](docs/architecture.md) for module ownership and shared interfaces. Check `git status --short` before editing. Preserve existing workspace changes.
- Write code, comments and technical documentation in English. Communicate with the project owner in German. Ask about major product changes. Keep decisions and status in the existing project documents.
- Coordinate file ownership with the integration lead before editing from specialized chats. Use distinct branches and separate working copies for concurrent tasks. Report intended files, contract changes and acceptance tests. The lead integrates changes and owns shared contracts, plugin wiring, this file and the roadmap.
- Target QGIS 3.44 LTR with Python and `qgis.PyQt`. Prefer existing QGIS/GDAL functionality and avoid additional runtime dependencies. Verify APIs against the target runtime. Keep QGIS 4 claims out of metadata until tested.
- Follow PEP 8, type shared interfaces and use stable error codes and contextual QGIS logging. Keep Qt widgets, project-owned objects and layer publication on the main thread.
- Use bounded, explicit opt-in downloads. Verify provider endpoints, formats, attribution and product-specific terms before enabling an integration. Keep license metadata attached to results. Never commit secrets, user paths, cache files or real project data.
- Work in small, testable milestones. Add regression tests for new behavior and use synthetic fixtures for routine tests. Run [the documented checks](docs/testing.md) appropriate to the change. Record the exact runtime and any unverified paths.
- Keep QGIS load, unload and reload working. Update affected docs and the changelog with changes. Publish, push or contact external parties only with owner approval.

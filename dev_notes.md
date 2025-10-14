# Dev Notes

- [NOTE:dev_notes:2025-10-14:bootstrap] Established FDMC+ compliant skeleton for Halcyon MCP playground, including core/agents layout and rule configuration.
- [NOTE:dev_notes:2025-10-14:test-suite] Introduced pytest suite covering TODO injection safety and telemetry logging; tests executed via `.venv/bin/python -m pytest`.
- [NOTE:dev_notes:2025-10-14:coverage-gate] Added RUN_TESTS/APPLY_PATCH execution handlers and CLI coverage gate enforcing `rules/halcyon_rules.json` thresholds.
- [NOTE:dev_notes:2025-10-14:telemetry-dashboard] Introduced telemetry/task dashboards and coverage-driven TODO hardening hook (`halcyon coverage check`).
- [NOTE:dev_notes:2025-10-14:todo-sync] Added sprint card ingestion via `halcyon todos sync` to keep `todo_digest.json` aligned with planning artifacts.
- [NOTE:dev_notes:2025-10-14:pm-tui] Exposed `halcyon telemetry dashboard --tui` for curses-based PM console.
- [NOTE:dev_notes:2025-10-14:coverage-mapping] Coverage gate now auto-hardens sprint TODOs containing "coverage" or passed via `--todo-id`.
- [NOTE:dev_notes:2025-10-14:demo-telemetry] Added `halcyon demo seed-telemetry` and `reset-telemetry` commands for PM demos.
- [NOTE:dev_notes:2025-10-14:anno-capsule-plan] Completed Anno research audit; recorded hybrid capsule strategy: optional activation via `halcyon tools activate anno`, NDJSON ingestion bridge into dev graph, FDMC logging adapter, and coverage+policy gaps to address in Sprint 008 (see `sprint_cards/2025-02-anno-hardening.md`).
- [NOTE:dev_notes:2025-10-14:anno-hardening] Implemented Sprint 008 core deliverables: shipped `halcyon_tools/anno` manifest + CLI verbs (activate/status/health), NDJSON ingestion bridge with capsule persistence, c8 coverage gate & batch-fetch integration tests, config schema validation, digest auto-alignment, and FDMC provenance logging across Anno service/routes.

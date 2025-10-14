# Sprint 008 - Anno Hardening & Capsule Prep

## Goals
- Bring `tools/anno` up to FDMC+ readiness so it can ship as an optional Halcyon tool capsule.
- Establish repeatable activation and telemetry flows for research-grade web ingestion.
- Capture provenance of hardening work for future autonomous upgrades.

## Develop
- [x] add `halcyon_tools/anno` capsule manifest with start/stop commands, health probe, and capability metadata
- [x] implement NDJSON-to-dev-graph bridge that stores provenance, checksums, and confidence in Halcyon capsules
- [x] create CLI verbs (`halcyon tools activate|status anno`) that orchestrate environment checks and registration

## Test
- [x] introduce c8/coverage pipeline for `tools/anno` with ≥85% threshold and CI-friendly command
- [x] add integration test covering `/v1/content/batch-fetch` streaming events and policy enforcement toggles
- [x] verify tool activation flow via smoke test that runs `tools/anno` health check inside sandboxed session

## Harden
- [x] pipe critical Anno events through FDMC logging adapter so `system_log.md` reflects research actions
- [x] ensure new modules expose docstrings/TSDoc and log provenance (agent + model) for task dispatch
- [x] update `.halcyon_config.yaml` schema to guard required env vars, ports, and lockable tool binaries

## Document
- [x] record hardening decisions and validation evidence in `dev_notes.md` with links to Validation Summary
- [x] author `docs/anno_tool_capsule.md` playbook describing activation, auth, telemetry, and teardown
- [x] append TODO digest entries mapping capsule work to responsible agent flows and sprint IDs

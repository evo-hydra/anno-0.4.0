# Anno Tool Capsule Specification

Halcyon treats Anno as an optional, FDMC-compliant research capsule that agents can activate when deep web reconnaissance is required. This document captures the activation workflow, configuration surfaces, and hardening checkpoints referenced in `sprint_cards/2025-02-anno-hardening.md`.

## Capsule Overview
- **Capability ID:** `research_ingest.anno`
- **Entrypoint:** `tools/anno` (Node 18+, TypeScript build)
- **Primary Endpoints:** `POST /v1/content/fetch`, `POST /v1/content/batch-fetch`, `GET /health`, `GET /metrics`
- **Output Format:** NDJSON stream of `{metadata,node,provenance,confidence,done}` events
- **Consumers:** `halcyon_core.halcyon_graph`, future semantic search capsule, audit tooling

## Activation Flow
1. `halcyon tools activate anno --port <port> [--dry-run]`
   - Loads manifest from `halcyon_tools/anno/manifest.yaml` and validates runtime requirements (Node ≥18, optional Redis).
   - Computes environment variables (port, policy dir, rendering flags) and records status under `~/.halcyon/storage/tools/anno/status.json`.
   - FDMC logs the activation intent to `system_log.md` and exposes health probe URL for external orchestration.
2. Health probe checks:
   - `halcyon tools health anno` executes the manifest-defined probe.
   - `GET /health` → status `healthy|degraded`.
   - `GET /metrics` parsed for fetch/render counters.
3. Registration:
   - Announce capability to Halcyon Core Service: payload includes port, auth token, rendering mode.
   - Store capsule metadata in `capsules/<project>/manifest.json`.
4. Telemetry bridge:
   - FDMC log adapter records activation outcome in `system_log.md`.
   - Telemetry recorder tracks request counts, latency, failure reasons.

## Configuration Surface
`tools/anno/src/config/env.ts` already ingests env vars; Halcyon extends `.halcyon_config.yaml` with:

```yaml
tools:
  anno:
    enabled: true
    port: 5213
    env:
      RENDERING_ENABLED: "true"
      REDIS_ENABLED: "false"
      POLICY_DIR: "{{ project_root }}/tools/anno/src/policies"
    cache_dir: "{{ project_root }}/.halcyon/cache/anno"
    runtime: node18
    lock_binaries:
      - tools/anno/dist/server.js
```

Future schema work (Sprint 008) will enforce required keys, lock sensitive binaries, and support multiple named instances.

## NDJSON → Dev Graph Bridge
`halcyon_core/anno_bridge.py` ingests NDJSON streams and:
- Subscribes to Anno events, tagging each node with URL, hash, and confidence, then deduplicates per checksum.
- Persists raw streams plus structured payloads under `capsules/<project>/anno/<capsule_id>.json`.
- Emits FDMC log entries summarizing captured nodes and checksum references, while telemetry records `ANNO_INGEST` task results.
- Creates capsules linked to source URLs so future embedding jobs can attach provenance or trigger re-ingestion.

## Hardening Checklist (Sprint 008 Status)
- **Develop:** ✅ Capsule manifest, CLI verbs, ingestion bridge landed in repo.
- **Test:** ✅ c8 coverage enforcement, batch-fetch streaming regression, and CLI health smoke test.
- **Harden:** ✅ FDMC logging adapter with provenance metadata plus `.halcyon_config.yaml` guardrails.
- **Document:** ✅ Dev note, playbook refresh, and automated digest alignment.

## Open TODO References
- `sprint_cards/2025-02-anno-hardening.md`
- Residual TODO IDs: _None_

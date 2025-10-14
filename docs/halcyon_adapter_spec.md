# Halcyon Hybrid Deployment Specification

Version: 0.1 draft  
Status: Approved for design drafting  
Author: Codex (agent)  
Last updated: 2024-xx-xx

## 1. Purpose

Define the contract between the Halcyon Core Service (HCS) and per-project Halcyon Adapter Pack (HAP). The goal is to run a single always-on MCP playground that can attach to any local project while keeping project-specific assets inside each repository.

## 2. Architecture Overview

- **Halcyon Core Service (HCS)**: Long-running daemon providing orchestration, policy enforcement, memory graph, voice loop, telemetry, and PM console.
- **Halcyon Adapter Pack (HAP)**: Lightweight bundle committed to each repository. Hosts config, sprint assets, and a small bridge process that exposes file system and runtime operations to HCS.
- **Communication Channel**: Local gRPC over Unix socket (preferred) with optional WebSocket fallback for non-Unix platforms. All messages are JSON-serializable payloads wrapped in protocol buffers (or flat JSON during prototype stage).

```
┌──────────────────────────────────────────┐
│ Halcyon Core Service                     │
│  - Agent orchestrator                    │
│  - Policy engine                         │
│  - Unified resource graph + embeddings   │
│  - Voice + PM console                    │
│  - Telemetry + provenance                │
└───────────────▲──────────────────────────┘
                │ gRPC bridge (secure)
┌───────────────┴──────────────────────────┐
│ Halcyon Adapter Pack (per repo)          │
│  .halcyon/adapter.py (bridge process)    │
│  .halcyon_config.yaml                    │
│  sprint_cards/                           │
│  dev_notes.md                            │
│  wiki/ + playbooks/                      │
│  halcyon_log.md (project scoped)         │
└──────────────────────────────────────────┘
```

## 3. Adapter Pack Layout

```
repo/
└── .halcyon/
    ├── adapter.py               # entrypoint for bridge process
    ├── manifest.json            # generated; cache of latest attach handshake
    ├── policies/                # cached policy snapshots from HCS
    ├── capsules/                # optional local cache of context bundles
    ├── logs/adapter.log         # local runtime logs
    └── tmp/                     # scratch area for task artifacts
├── .halcyon_config.yaml         # declarative project config
├── sprint_cards/                # markdown cards
├── wiki/                        # project docs
├── playbooks/                   # procedural guides
├── halcyon_log.md               # append-only project activity
└── todo_digest.md               # injected + completed TODO ledger
```

### 3.1 `.halcyon_config.yaml`

Minimal schema (YAML):

```
project:
  id: dk-engine
  name: Dark Knight Engine
  language: python
  default_branch: main
paths:
  include:
    - src/
    - tests/
  exclude:
    - vendor/
    - build/
agents:
  preferred:
    scaffold: codex-latest
    refactor: claude-3-opus
    debug: cursor
policies:
  require_test: true
  minimum_test_coverage: 0.85
  lock_files:
    - vault_config.py
runtime:
  python: 3.11
  node: null
```

HCS validates this schema on attach and may push back policy overrides (see Section 5.3).

## 4. Handshake Lifecycle

1. **Discovery**: Developer runs `halcyon attach` inside repo or the PM console issues `halcyon connect <path>`. The command spawns `.halcyon/adapter.py serve`.
2. **AttachRequest**: Adapter opens socket to HCS (`~/.halcyon/core.sock`) and sends AttachRequest with project metadata and hashed policy versions.
3. **AttachResponse**: HCS verifies project, returns policy snapshot, session token, telemetry enrichment settings, and requested capability list.
4. **HealthBeat**: Adapter sends periodic heartbeat with status, repo head commit, and outstanding task counts.
5. **Detach**: On user command or HCS shutdown, a Detach message flushes logs and closes channels. In-flight tasks receive cancellation notices.

### 4.1 Sequence Diagram (textual)

```
Adapter -> HCS: AttachRequest(project_id, config_hash, capabilities)
HCS -> Adapter: AttachResponse(session_token, policy_version, capsule_manifest)
Adapter -> HCS: HealthBeat(status, todo_count, coverage_snapshot)
HCS -> Adapter: TaskRequest(task_id, command, context_capsule_id, policy_flags)
Adapter -> HCS: TaskResult(task_id, status, outputs, metrics)
...
Adapter -> HCS: Detach(session_token, reason)
HCS -> Adapter: Ack
CLI -> HCS: ControlRequest(action=DISPATCH_TASK, task=...)
HCS -> CLI: ControlResponse(status=DISPATCHED, task_id=...)
```

### 4.2 Control Plane Requests

- External tooling (CLI, PM console) communicates with the core by issuing `ControlRequest` messages over the same socket endpoint.
- The primary control action today is `DISPATCH_TASK`, which immediately forwards a task payload to the attached project session (if online).
- Responses are returned synchronously via `ControlResponse`, allowing the PM surface to provide instant feedback.

## 5. Message Contracts (Draft)

### 5.1 AttachRequest

- `project_id` (string): stable identifier from config or derived from repo name.
- `root_path` (string): absolute path (for reference; HCS never hardcodes).
- `config_hash` (string): SHA256 of `.halcyon_config.yaml`.
- `capabilities` (object):
  - `fs_read`: boolean
  - `fs_write`: boolean
  - `run_tests`: boolean
  - `voice_proxy`: boolean (if adapter provides voice capture)
- `lock_status` (array): unresolved locked files, if any.
- `client_version` (string): adapter runtime version.

### 5.2 AttachResponse

- `session_token` (string, short-lived signed).
- `policy_version` (string): semantic version of current policy bundle.
- `policy_delta` (object): overrides to apply locally (e.g., updated coverage threshold).
- `capsule_manifest` (array): descriptors for context bundles stored by HCS (id, tags, size).
- `tasks_supported` (array): e.g., `["TODO_INJECT", "RUN_TEST", "GIT_COMMIT"]`.
- `heartbeat_interval_sec` (int).

### 5.3 PolicyUpdate

Whenever HCS updates policies, it sends:

- `policy_version` (string).
- `policy_diff` (object).
- `effective_at` (timestamp).
- `reason` (string).

Adapter stores copy under `.halcyon/policies/<version>.json` and acknowledges.

### 5.4 TaskRequest

- `task_id` (UUID string).
- `command` (enum): `TODO_INJECT`, `APPLY_PATCH`, `RUN_TESTS`, `RUN_PLAYBOOK`, `QUERY_GRAPH`, `COMMIT`.
- `parameters` (object): command-specific arguments.
- `context_capsule_id` (string|null): reference to context bundle for minimal token usage.
- `policy_flags` (object): e.g., `{"require_docstring": true}`.
- `timestamp` (string): ISO timestamp generated by HCS when dispatching.
- `deadline` (timestamp optional).

### 5.5 TaskResult

- `task_id` (string).
- `command` (string): echoes the originating command (if provided).
- `status` (enum): `SUCCESS`, `FAILED`, `SKIPPED`, `BLOCKED`.
- `summary` (string): short natural-language recap for PM console.
- `outputs` (object):
  - `files_changed` (array of `{path, diff_summary}`).
  - `tests_run` (array).
  - `logs` (array of log chunks) when needed.
- `metrics` (object):
  - `runtime_sec`
  - `token_estimate`
  - model-specific fields if agent used.
- `provenance` (object): agent + model identifiers to support audit trails.
- `next_steps` (array): optional TODO seeds.

### 5.6 HealthBeat

- `session_token`.
- `timestamp`.
- `status` (`IDLE`, `RUNNING`, `BLOCKED`, `ERROR`).
- `todo_digest_state` (hash + counts).
- `coverage_snapshot` (float or null).
- `last_commit` (hash).
- `alerts` (array of strings).

### 5.7 Detach

- `session_token`.
- `reason` (`USER_REQUEST`, `SHUTDOWN`, `ERROR`).
- `pending_tasks` (array of ids still running).

### 5.8 ControlRequest

- `action` (string): e.g., `DISPATCH_TASK`.
- `project_id` (string).
- `task` (object): task payload identical to TaskRequest payload sans timestamp (core adds timestamp during dispatch).

### 5.9 ControlResponse

- `status` (string): `DISPATCHED`, `NOT_ATTACHED`, `ERROR`, etc.
- `task_id` (string, optional): echoes the task id when provided.
- `message` (string, optional): human-readable error context.

## 6. CLI Surface (prototype)

- `halcyon up`: start the core service daemon.
- `halcyon status`: show transport details and currently attached sessions.
- `halcyon dispatch <project> <command>`: push a task to the attached adapter via the control channel.
- `halcyon detach <project>`: remove cached session manifest (manual cleanup).
- `halcyon capsules list <project>`: list capsules known to the core.
- `halcyon capsules create <project> --summary ...`: register capsule metadata.
- `halcyon telemetry summary`: inspect aggregated task metrics.
- `halcyon coverage check`: run pytest with coverage, enforce FDMC+ thresholds, and harden sprint TODOs (explicit `--todo-id` or descriptions containing "coverage").
- `halcyon telemetry dashboard`: combined summary + latest events from task log.
- `halcyon telemetry tasks`: grouped task board view for PMs.
- `halcyon todos sync`: parse sprint cards and update `todo_digest.json` entries.
- `halcyon telemetry dashboard --tui`: opens curses-based PM dashboard for live monitoring.

Future revisions will expand the control plane with richer PM commands (`halcyon pm-status`, live task streaming, etc.).

## 7. Unified Resource Graph & Context Capsules

- HCS stores primary graph (TODO ↔ file ↔ sprint ↔ agent). Adapter pushes deltas via TaskResult or explicit `GraphUpdate` messages.
- Context capsules encapsulate frequently needed material (file snippets, dev notes, sprint excerpts). Capsules live in HCS storage and may be mirrored under `.halcyon/capsules/` for offline use.
- Capsule schema:
  - `capsule_id`
  - `project_id`
  - `created_at`
  - `source_paths`
  - `embedding_signature` (hash referencing vector store entry)
  - `summary`
  - `size_bytes`

Adapters reference capsules by id to avoid repeated large prompt payloads.

## 8. Telemetry & Provenance

- All TaskResult messages include `metrics.token_estimate` so HCS can optimize agent routing.
- HCS aggregates per-agent success rate, average runtime, token cost, and surfaces in PM console.
- Provenance tagging: adapter writes commit metadata string `[halcyon][agent-id:model-version] <summary>` when executing `COMMIT` tasks.
- Telemetry retention policy configurable in HCS (`settings/telemetry.yaml`). Default: keep 30 days, anonymize per project id.
- Prototype implementation writes newline-delimited JSON events to `~/.halcyon/storage/logs/telemetry.log`.

## 9. Security Considerations

- Mutual auth: session tokens signed by HCS; adapters verify via shared secret stored in user profile (`~/.halcyon/credentials`).
- Locked file list enforced both sides. HCS blocks TaskRequest touching locked paths; adapter double-checks before writes.
- Sandboxed execution: adapter optionally runs tasks inside venv or container. Manifest advertises sandbox type.
- Audit trail: HCS writes append-only event log with message hashes and results. Adapter mirrors critical events in `halcyon_log.md`.

## 10. Failure Handling

- If AttachResponse not received, adapter retries with exponential backoff (max 5 attempts).
- Heartbeat timeout triggers `PROJECT_LOST` alert for PM console.
- Task failure semantics: on `FAILED`, HCS may reroute to alternate agent or request human review. Adapter must always return best-effort summary to reduce follow-up prompts.

## 11. Open Questions (to resolve in next iteration)

- Should HCS push container images or venv specs to adapters to standardize toolchains?
- How to represent project-specific secrets securely when adapters run commands (integration with local secret manager?).
- Define minimal API for external editor integrations (e.g., Cursor) to subscribe to task updates.

---

This document will evolve into the authoritative reference once we begin the build phase. Feedback from PM or additional agents should be captured in `docs/halcyon_adapter_spec.md` via inline comments or tracked change notes.

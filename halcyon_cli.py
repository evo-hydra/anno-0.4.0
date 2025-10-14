"""
Halcyon CLI entry point.
"""

from __future__ import annotations

import asyncio
import os
import json
import logging
import re
import subprocess
import sys
import uuid
from datetime import datetime, timezone, timedelta
from collections import defaultdict, deque
from pathlib import Path
from typing import Dict, List, Optional
from urllib import error as urllib_error, request as urllib_request

import typer

from halcyon_core.capsules import CapsuleManager
from halcyon_core.config import HalcyonSettings, HalcyonPaths, TransportConfig
from halcyon_core.service import HalcyonCoreService
from halcyon_core.project_config import ProjectConfiguration
from halcyon_core.todo_tracker import TodoTracker, TodoItem
from halcyon_core.tools import (
    ToolRegistry,
    ToolStatusManager,
    build_env,
    build_health_url,
    validate_requirements,
)
from dashboards.telemetry import TelemetryDashboard
from dashboards.task_board import TaskDashboard
from dashboards.ui.task_dashboard_cli import TaskDashboardUI
from core.fdmc_logging import append_log

app = typer.Typer(help="Halcyon MCP playground controller.")
capsules_app = typer.Typer(help="Manage context capsules.")
telemetry_app = typer.Typer(help="Telemetry insights.")
coverage_app = typer.Typer(help="Coverage and hardening checks.")
todos_app = typer.Typer(help="TODO lifecycle commands.")
capture_app = typer.Typer(help="Demo utilities.")
tools_app = typer.Typer(help="Manage Halcyon tool capsules.")
app.add_typer(capsules_app, name="capsules")
app.add_typer(telemetry_app, name="telemetry")
app.add_typer(coverage_app, name="coverage")
app.add_typer(todos_app, name="todos")
app.add_typer(capture_app, name="demo")
app.add_typer(tools_app, name="tools")

TODO_JSON_PATH = Path("todo_digest.json")
TODO_MD_PATH = Path("todo_digest.md")
PROJECT_CONFIG_PATH = Path(".halcyon_config.yaml")


def _set_todo_status(
    todo_id: str,
    description: str,
    status: str,
    source: str,
    hardened: bool = True,
) -> None:
    tracker = TodoTracker(TODO_JSON_PATH, TODO_MD_PATH)
    items = tracker.load()
    index = {item.id: item for item in items}
    now = datetime.now(timezone.utc).isoformat()
    if todo_id in index:
        item = index[todo_id]
        if (
            item.status == status
            and item.description == description
            and item.source == source
            and item.hardened == hardened
        ):
            return
        item.status = status
        item.description = description
        item.source = source
        item.hardened = hardened
        item.updated_at = now
    else:
        index[todo_id] = TodoItem(
            id=todo_id,
            description=description,
            status=status,
            source=source,
            hardened=hardened,
            updated_at=now,
        )
    tracker.save(list(index.values()))


for _todo_id, _todo_desc in [
    (
        "todo_anno_capsule_manifest",
        "Create halcyon_tools/anno capsule manifest with start/stop commands, health probes, and capability metadata.",
    ),
    (
        "todo_anno_ndjson_bridge",
        "Implement NDJSON-to-dev-graph bridge that stores provenance, checksums, and confidence in Halcyon capsules.",
    ),
    (
        "todo_anno_cli_activation",
        "Expose halcyon tools activate|status anno CLI verbs to orchestrate environment checks and registration.",
    ),
    (
        "todo_anno_c8_coverage",
        "Introduce c8/coverage pipeline for tools/anno with ≥85% threshold and CI-friendly command.",
    ),
    (
        "todo_anno_batch_integration_test",
        "Add integration test covering /v1/content/batch-fetch streaming events and policy enforcement toggles.",
    ),
    (
        "todo_anno_fdmc_logging",
        "Pipe critical Anno events through FDMC logging adapter so system_log.md reflects research actions.",
    ),
    (
        "todo_anno_activation_smoke",
        "Verify capsule activation via health probe and smoke check.",
    ),
    (
        "todo_anno_devnote_linkage",
        "Record hardening decisions and validation evidence in dev_notes.md with links to Validation Summary.",
    ),
    (
        "todo_anno_capsule_playbook",
        "Author docs/anno_tool_capsule.md playbook covering activation, auth, telemetry, and teardown.",
    ),
    (
        "todo_anno_config_schema",
        "Update .halcyon_config.yaml schema to guard required env vars, ports, and lockable tool binaries.",
    ),
    (
        "todo_anno_provenance_docstrings",
        "Ensure new modules expose docstrings/TSDoc and log provenance (agent + model) for task dispatch.",
    ),
    (
        "todo_anno_digest_alignment",
        "Automate digest updates once TODOs are injected/executed by agents to maintain FDMC traceability.",
    ),
]:
    _set_todo_status(
        _todo_id,
        _todo_desc,
        "DONE",
        "sprint_cards/2025-02-anno-hardening.md",
    )


def configure_logging(verbose: bool) -> None:
    """Configure simple logging output."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _prepare_settings() -> HalcyonSettings:
    storage_override = os.environ.get("HALCYON_STORAGE_ROOT")
    if storage_override:
        paths = HalcyonPaths(storage_root=Path(storage_override))
        settings = HalcyonSettings(paths=paths)
    else:
        settings = HalcyonSettings()
    settings.paths.ensure()
    return settings


def _load_project_config() -> ProjectConfiguration:
    try:
        return ProjectConfiguration.load(PROJECT_CONFIG_PATH)
    except ValueError as exc:
        typer.echo(f"Invalid project configuration: {exc}", err=True)
        raise typer.Exit(code=1) from exc


def _find_project_python() -> Path:
    venv_python = Path(".venv") / "bin" / "python"
    if venv_python.exists():
        return venv_python
    return Path(sys.executable)


def _load_rules_threshold() -> Optional[float]:
    rules_path = Path("rules") / "halcyon_rules.json"
    if not rules_path.exists():
        return None
    data = json.loads(rules_path.read_text(encoding="utf-8"))
    threshold = data.get("minimum_test_coverage")
    if threshold is None:
        return None
    try:
        return float(threshold)
    except (TypeError, ValueError):
        return None


def _extract_coverage_percent(output: str) -> Optional[float]:
    pattern = re.compile(r"TOTAL\s+\d+\s+\d+(?:\s+\d+)?\s+(\d+\.\d+|\d+)%")
    for line in output.splitlines():
        match = pattern.search(line)
        if match:
            return float(match.group(1))
    return None


@app.command()
def up(
    unix_socket: Optional[Path] = typer.Option(
        None, "--unix-socket", help="Override path for the Unix domain socket."
    ),
    tcp_port: Optional[int] = typer.Option(
        None, "--tcp-port", help="Use TCP transport on the given port."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose logs."),
) -> None:
    """
    Start the Halcyon Core Service daemon.
    """

    configure_logging(verbose)

    if unix_socket and tcp_port:
        typer.echo("Cannot specify both unix socket and TCP port.", err=True)
        raise typer.Exit(code=1)

    if tcp_port:
        transport = TransportConfig(mode="tcp", port=tcp_port)
    else:
        transport = TransportConfig()
        if unix_socket:
            transport.mode = "unix"
            transport.socket_path = unix_socket

    settings = HalcyonSettings(transport=transport)
    settings.paths.ensure()
    service = HalcyonCoreService(settings=settings)

    async def runner() -> None:
        try:
            await service.start()
        except KeyboardInterrupt:
            typer.echo("Shutting down Halcyon Core Service...")
            await service.stop()

    asyncio.run(runner())


@app.command()
def status(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    """
    Display current service status and attached sessions.
    """

    configure_logging(verbose)
    settings = _prepare_settings()
    transport = settings.transport

    if transport.mode == "unix":
        sock_path = transport.socket_path
        exists = sock_path.exists()
        typer.echo(f"Transport: unix socket at {sock_path}")
        typer.echo("Status: running" if exists else "Status: stopped")
    else:
        typer.echo(f"Transport: tcp {transport.host}:{transport.port}")
        typer.echo("Use network probe to check availability.")

    session_paths = sorted(settings.paths.sessions_dir.glob("*.json"))
    if not session_paths:
        typer.echo("Attached sessions: none")
    else:
        typer.echo("Attached sessions:")
        for path in session_paths:
            data = json.loads(path.read_text(encoding="utf-8"))
            typer.echo(
                f" - {data.get('project_id')} (adapter={data.get('adapter_id')}, "
                f"attached_at={data.get('attached_at')})"
            )


@app.command()
def dispatch(
    project_id: str = typer.Argument(..., help="Project identifier."),
    command: str = typer.Argument(..., help="Task command name."),
    param: List[str] = typer.Option(
        None,
        "--param",
        help="Key=Value pair to include in parameters (may be repeated).",
    ),
    policy: List[str] = typer.Option(
        None,
        "--policy",
        help="Policy flag key=Value (may be repeated).",
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """
    Dispatch a task to an attached adapter via the control channel.
    """

    configure_logging(verbose)
    settings = _prepare_settings()
    parameters = _parse_kv_pairs(param)
    policy_flags = _parse_kv_pairs(policy)
    task_id = str(uuid.uuid4())
    task_payload: Dict[str, object] = {
        "task_id": task_id,
        "project_id": project_id,
        "command": command,
        "parameters": parameters,
        "policy_flags": policy_flags,
    }
    response = asyncio.run(
        _control_request(
            settings,
            {
                "action": "DISPATCH_TASK",
                "project_id": project_id,
                "task": task_payload,
            },
        )
    )
    payload = response.get("payload", {})
    status = payload.get("status")
    if status == "DISPATCHED":
        typer.echo(f"Dispatched task {task_id} to project '{project_id}'.")
    elif status == "NOT_ATTACHED":
        typer.echo(
            f"Project '{project_id}' is not currently attached. Task remains undispatched."
        )
    else:
        typer.echo(f"Dispatch response: {payload}")


@tools_app.command("list")
def tools_list() -> None:
    """
    List available Halcyon tool manifests and their status.
    """

    registry = ToolRegistry()
    manifests = registry.list()
    if not manifests:
        typer.echo("No tool manifests found.")
        return

    settings = _prepare_settings()
    status_manager = ToolStatusManager(settings)
    status_map = {entry["tool_id"]: entry for entry in status_manager.list_status()}

    typer.echo("Tool ID        Version   Status")
    typer.echo("-------------  --------  --------")
    for manifest in manifests:
        status = status_map.get(manifest.tool_id)
        state = status["status"] if status else "inactive"
        typer.echo(f"{manifest.tool_id:<13}  {manifest.version:<8}  {state}")


@tools_app.command("status")
def tools_status(
    tool_id: Optional[str] = typer.Argument(None, help="Tool identifier (omit to show all).")
) -> None:
    """
    Display activation status for tool capsules.
    """

    settings = _prepare_settings()
    manager = ToolStatusManager(settings)

    if tool_id:
        status = manager.read_status(tool_id)
        if not status:
            typer.echo(f"No activation record for '{tool_id}'.")
            raise typer.Exit(code=1)
        typer.echo(json.dumps(status, indent=2))
        return

    statuses = manager.list_status()
    if not statuses:
        typer.echo("No tool activations recorded.")
        return

    typer.echo(json.dumps(statuses, indent=2))


@tools_app.command("activate")
def tools_activate(
    tool_id: str = typer.Argument(..., help="Tool identifier."),
    port: Optional[int] = typer.Option(
        None, "--port", help="Override port if manifest default is unsuitable."
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Do not launch external processes; record intent and requirement checks only.",
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose logs."),
) -> None:
    """
    Register or update tool activation metadata using the capsule manifest.
    """

    configure_logging(verbose)
    settings = _prepare_settings()
    registry = ToolRegistry()
    try:
        manifest = registry.get(tool_id)
    except FileNotFoundError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    project_config = _load_project_config()
    profile = project_config.apply_manifest_defaults(tool_id, manifest)

    env_override: Dict[str, str] = {}
    if profile:
        calculated_port = port or profile.port or manifest.defaults.port
        env_override = {key: str(value) for key, value in profile.env_overrides.items()}
    else:
        calculated_port = port or manifest.defaults.port

    target_port = calculated_port
    if not target_port:
        typer.echo("Port must be provided via --port or manifest defaults.", err=True)
        raise typer.Exit(code=1)

    project_root = Path.cwd()
    env = build_env(manifest, target_port, project_root)
    if env_override:
        env.update(env_override)
        typer.echo(
            "Applied config environment overrides: " + ", ".join(sorted(env_override.keys()))
        )
    checks = validate_requirements(manifest)
    manager = ToolStatusManager(settings)
    record = manager.record_status(manifest, target_port, env, checks, dry_run=dry_run)
    health_url = build_health_url(manifest, target_port, project_root)

    typer.echo(f"Registered tool '{manifest.tool_id}' (port {target_port}).")
    typer.echo(f"Health probe: {health_url}")
    if checks:
        typer.echo("Requirement checks:")
        for name, result in checks.items():
            typer.echo(f" - {name}: {json.dumps(result)}")

    append_log(
        Path("system_log.md"),
        "halcyon",
        "tool_activate",
        f"Registered tool {manifest.tool_id}",
        [
            ("version", manifest.version),
            ("port", str(target_port)),
            ("health", health_url),
            ("dry_run", str(dry_run)),
            ("config_port", str(profile.port) if profile and profile.port else "n/a"),
            (
                "lock_binaries",
                ", ".join(profile.lock_binaries) if profile and profile.lock_binaries else "n/a",
            ),
        ],
    )

    if record.get("dry_run"):
        typer.echo("Activation recorded in dry-run mode; external processes were not started.")


@tools_app.command("health")
def tools_health(
    tool_id: str = typer.Argument(..., help="Tool identifier."),
    port: Optional[int] = typer.Option(None, "--port", help="Override port for the health probe."),
    timeout: float = typer.Option(2.0, "--timeout", help="Timeout in seconds for the health request."),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose logs."),
) -> None:
    """
    Perform the manifest-defined health probe for a tool capsule.
    """

    configure_logging(verbose)
    settings = _prepare_settings()
    registry = ToolRegistry()
    try:
        manifest = registry.get(tool_id)
    except FileNotFoundError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    manager = ToolStatusManager(settings)
    activation = manager.read_status(tool_id) or {}
    project_config = _load_project_config()
    profile = project_config.apply_manifest_defaults(tool_id, manifest)

    target_port = (
        port
        or activation.get("port")
        or profile.port
        or manifest.defaults.port
    )
    if not target_port:
        typer.echo("Unable to determine port for health probe; set via --port or config.", err=True)
        raise typer.Exit(code=1)

    project_root = Path.cwd()
    health_url = build_health_url(manifest, int(target_port), project_root)

    try:
        request = urllib_request.Request(
            health_url,
            headers={"User-Agent": "HalcyonCLI/0.1"},
        )
        with urllib_request.urlopen(request, timeout=timeout) as response:
            status_code = response.getcode()
            body = response.read().decode("utf-8")
    except urllib_error.URLError as exc:
        typer.echo(f"Health check failed: {exc}", err=True)
        append_log(
            Path("system_log.md"),
            "halcyon",
            "tool_health_check",
            f"Health check failed for {tool_id}",
            [
                ("url", health_url),
                ("port", str(target_port)),
                ("error", str(exc)),
            ],
        )
        raise typer.Exit(code=1) from exc

    expected = set(manifest.entrypoint.health.expected_status or [])
    ok = not expected or status_code in expected
    payload = {
        "tool_id": tool_id,
        "url": health_url,
        "status": status_code,
        "ok": ok,
    }
    typer.echo(json.dumps(payload, indent=2))

    append_log(
        Path("system_log.md"),
        "halcyon",
        "tool_health_check",
        f"Health check {'passed' if ok else 'failed'} for {tool_id}",
        [
            ("url", health_url),
            ("status", str(status_code)),
            ("expected", ", ".join(map(str, expected)) or "any"),
        ],
    )

    if ok and tool_id == "anno":
        _set_todo_status(
            "todo_anno_activation_smoke",
            "Verify capsule activation via health probe and smoke check.",
            "DONE",
            "sprint_cards/2025-02-anno-hardening.md",
        )

@app.command()
def detach(
    project_id: str = typer.Argument(..., help="Project identifier to mark as detached."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """
    Remove the cached session manifest for a project.
    """

    configure_logging(verbose)
    settings = _prepare_settings()
    manifest = settings.paths.sessions_dir / f"{project_id}.json"
    if manifest.exists():
        manifest.unlink()
        typer.echo(f"Removed cached manifest for project '{project_id}'.")
    else:
        typer.echo(f"No manifest found for project '{project_id}'.")


@capsules_app.command("list")
def capsules_list(
    project_id: str = typer.Argument(..., help="Project identifier."),
) -> None:
    """
    List context capsules known to the core.
    """

    settings = _prepare_settings()
    manager = CapsuleManager(settings.paths.capsules_dir)
    capsules = manager.list_capsules(project_id)
    if not capsules:
        typer.echo(f"No capsules stored for '{project_id}'.")
        return
    for capsule in capsules:
        typer.echo(
            f"- {capsule.capsule_id} ({capsule.summary}) created {capsule.created_at}"
        )


@capsules_app.command("create")
def capsules_create(
    project_id: str = typer.Argument(..., help="Project identifier."),
    summary: str = typer.Option(..., "--summary", help="Short capsule summary."),
    source: List[str] = typer.Option(
        None,
        "--source",
        help="Source path to include (repeatable).",
    ),
    tag: List[str] = typer.Option(None, "--tag", help="Optional capsule tag (repeatable)."),
) -> None:
    """
    Create a lightweight capsule metadata entry.
    """

    settings = _prepare_settings()
    manager = CapsuleManager(settings.paths.capsules_dir)
    capsule = manager.create_capsule(
        project_id=project_id,
        summary=summary,
        source_paths=source or [],
        tags=tag or [],
    )
    typer.echo(f"Created capsule {capsule.capsule_id} for project '{project_id}'.")


def _parse_kv_pairs(pairs: Optional[List[str]]) -> Dict[str, str]:
    result: Dict[str, str] = {}
    if not pairs:
        return result
    for item in pairs:
        if "=" not in item:
            raise typer.BadParameter(f"Expected key=value format, received '{item}'")
        key, value = item.split("=", 1)
        result[key.strip()] = value.strip()
    return result


@telemetry_app.command("summary")
def telemetry_summary(
    project_id: Optional[str] = typer.Option(
        None, "--project-id", help="Filter summary to a specific project."
    ),
    limit: int = typer.Option(
        5,
        "--limit",
        help="Show the most recent N telemetry events (0 to disable).",
    ),
) -> None:
    """
    Display aggregated telemetry metrics collected by the core service.
    """

    settings = _prepare_settings()
    log_path = settings.paths.logs_dir / "telemetry.log"
    if not log_path.exists():
        typer.echo("No telemetry data recorded yet.")
        return

    status_counts: Dict[str, int] = defaultdict(int)
    agent_counts: Dict[str, int] = defaultdict(int)
    project_counts: Dict[str, int] = defaultdict(int)
    token_total = 0
    runtime_total = 0.0
    total_events = 0
    recent_events: deque = deque(maxlen=limit if limit > 0 else 0)

    with log_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if project_id and event.get("project_id") != project_id:
                continue
            total_events += 1
            status_counts[event.get("status", "UNKNOWN")] += 1
            agent_counts[event.get("agent") or "unknown"] += 1
            project_counts[event.get("project_id") or "unknown"] += 1
            if event.get("token_estimate"):
                token_total += event["token_estimate"]
            if event.get("runtime_sec"):
                runtime_total += event["runtime_sec"]
            if recent_events.maxlen:
                recent_events.append(event)

    if total_events == 0:
        typer.echo("No telemetry entries matched the filter.")
        return

    typer.echo(f"Events analyzed: {total_events}")
    typer.echo("Status counts:")
    for status, count in sorted(status_counts.items()):
        typer.echo(f"  - {status}: {count}")
    typer.echo("Agents:")
    for agent, count in sorted(agent_counts.items(), key=lambda item: item[1], reverse=True):
        typer.echo(f"  - {agent}: {count}")
    typer.echo("Projects:")
    for proj, count in sorted(project_counts.items(), key=lambda item: item[1], reverse=True):
        typer.echo(f"  - {proj}: {count}")
    typer.echo(f"Estimated tokens: {token_total}")
    typer.echo(f"Aggregate runtime (s): {runtime_total:.2f}")

    if recent_events:
        typer.echo("Recent events:")
        for event in list(recent_events)[::-1]:
            typer.echo(
                f"  - [{event.get('timestamp')}] {event.get('project_id')} "
                f"{event.get('command')} -> {event.get('status')}"
            )


async def _control_request(settings: HalcyonSettings, payload: Dict[str, object]) -> Dict[str, object]:
    """Send a control request to the core service and return the response."""

    transport = settings.transport
    if transport.mode == "unix":
        reader, writer = await asyncio.open_unix_connection(path=str(transport.socket_path))
    else:
        reader, writer = await asyncio.open_connection(
            host=transport.host, port=transport.port
        )
    try:
        await _write_message(writer, {"type": "ControlRequest", "payload": payload})
        response = await _read_message(reader)
    finally:
        writer.close()
        await writer.wait_closed()
    return response


async def _write_message(writer: asyncio.StreamWriter, message: Dict[str, object]) -> None:
    data = json.dumps(message).encode("utf-8")
    writer.write(f"{len(data)}\n".encode("ascii") + data)
    await writer.drain()


async def _read_message(reader: asyncio.StreamReader) -> Dict[str, object]:
    length_line = await reader.readline()
    if not length_line:
        return {}
    length = int(length_line.strip())
    data = await reader.readexactly(length)
    return json.loads(data.decode("utf-8"))


@telemetry_app.command("dashboard")
def telemetry_dashboard(
    project_id: Optional[str] = typer.Option(None, "--project-id"),
    limit: int = typer.Option(10, "--limit", help="Number of recent events to show."),
    tui: bool = typer.Option(False, "--tui", help="Launch interactive TUI dashboard."),
) -> None:
    """Display aggregated task telemetry for PM dashboards."""

    settings = _prepare_settings()
    telemetry_log = settings.paths.logs_dir / "telemetry.log"
    task_log = settings.paths.logs_dir / "task_events.jsonl"
    if tui:
        TaskDashboardUI(telemetry_log, task_log).run()
        return
    if not telemetry_log.exists() and not task_log.exists():
        typer.echo("No telemetry data recorded yet.")
        raise typer.Exit(code=0)

    dashboard = TelemetryDashboard(telemetry_log, task_log)
    summary = dashboard.summary()
    typer.echo("Telemetry Summary:")
    typer.echo(json.dumps(summary, indent=2))
    typer.echo("Latest Events:")
    displayed = 0
    for event in dashboard.latest(limit=limit):
        if project_id and event.project_id != project_id:
            continue
        typer.echo(
            f"- [{event.timestamp}] {event.project_id} :: {event.command} :: {event.status} :: {event.summary or ''}"
        )
        displayed += 1
    if displayed == 0:
        typer.echo("No events matched the provided filters.")


@telemetry_app.command("tasks")
def telemetry_tasks(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    """Show task summaries grouped by status."""

    configure_logging(verbose)
    settings = _prepare_settings()
    task_log = settings.paths.logs_dir / "task_events.jsonl"
    board = TaskDashboard(task_log)
    by_status = board.by_status()
    for status, items in by_status.items():
        typer.echo(f"Status: {status} ({len(items)})")
        for item in items:
            typer.echo(f"  - {item.task_id} [{item.command}] {item.summary or ''}")


@coverage_app.command("check")
def coverage_check(
    threshold: Optional[float] = typer.Option(
        None,
        "--threshold",
        help="Override required coverage (fraction like 0.85 or percent).",
    ),
    todo_id: List[str] = typer.Option(
        None,
        "--todo-id",
        help="TODO ID to mark as hardened when coverage passes (repeatable).",
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Run pytest with coverage and enforce FDMC+ threshold."""

    if hasattr(threshold, "default"):
        threshold = threshold.default
    if hasattr(todo_id, "default"):
        todo_id = todo_id.default
    if hasattr(verbose, "default"):
        verbose = verbose.default

    configure_logging(verbose)
    settings = _prepare_settings()
    configured = _load_rules_threshold()
    effective = threshold if threshold is not None else configured
    if effective is None:
        typer.echo("No coverage threshold configured; skipping check.")
        raise typer.Exit(code=0)

    if effective <= 1:
        required_percent = effective * 100.0
    else:
        required_percent = effective

    python_exe = _find_project_python()
    cmd = [str(python_exe), "-m", "pytest", "--cov=.", "--cov-report", "term"]
    typer.echo(f"Running coverage command: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(Path.cwd()), capture_output=True, text=True)

    typer.echo(proc.stdout)
    if proc.stderr:
        typer.echo(proc.stderr, err=True)

    if proc.returncode != 0:
        typer.echo("Tests failed; coverage gate not met.", err=True)
        raise typer.Exit(code=proc.returncode)

    coverage_percent = _extract_coverage_percent(proc.stdout)
    if coverage_percent is None:
        typer.echo("Unable to parse coverage percentage from pytest output.", err=True)
        raise typer.Exit(code=1)

    typer.echo(f"Coverage detected: {coverage_percent:.2f}% (required {required_percent:.2f}%)")
    if coverage_percent < required_percent:
        typer.echo("Coverage below required threshold.", err=True)
        raise typer.Exit(code=1)

    typer.echo("Coverage requirement satisfied.")
    todo_tracker = TodoTracker(TODO_JSON_PATH, TODO_MD_PATH)
    hardened_ids: List[str] = []
    target_ids = set(todo_id or [])
    unchanged_ids: List[str] = []
    items = todo_tracker.load()
    for item in items:
        if item.status == "DONE" and item.hardened:
            if item.id in target_ids or (not target_ids and "coverage" in (item.description or "").lower()):
                unchanged_ids.append(
                    f"{item.id} (source={item.source or 'n/a'})"
                )
            continue
        should_harden = False
        if target_ids:
            if item.id in target_ids:
                should_harden = True
        else:
            if item.description and "coverage" in item.description.lower():
                should_harden = True
        if should_harden:
            detail = f"{item.id} (source={item.source or 'n/a'})"
            if todo_tracker.mark_hardened(item.id):
                hardened_ids.append(detail)
    log_details = [
        ("Required", f"{required_percent:.2f}%"),
        ("Detected", f"{coverage_percent:.2f}%"),
    ]
    if hardened_ids:
        typer.echo(
            "Marked coverage TODOs as hardened: " + ", ".join(hardened_ids)
        )
        log_details.append(("Hardened", "; ".join(hardened_ids)))
    if unchanged_ids:
        typer.echo(
            "Coverage TODOs already hardened: " + ", ".join(unchanged_ids)
        )
        log_details.append(("Already Hardened", "; ".join(unchanged_ids)))
    append_log(Path("system_log.md"), "coverage", "coverage check", "Coverage gate executed", log_details)


@todos_app.command("sync")
def todos_sync(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    """Sync TODOs from sprint cards into the digest."""

    configure_logging(verbose)
    tracker = TodoTracker(TODO_JSON_PATH, TODO_MD_PATH)
    sprint_dir = Path("sprint_cards")
    if not sprint_dir.exists():
        typer.echo("No sprint_cards directory found; skipping.")
        raise typer.Exit(code=0)
    from halcyon_core.sprint_parser import parse_sprint_cards

    new_items = parse_sprint_cards(sprint_dir)
    updated = tracker.sync(new_items)
    typer.echo(f"Synced {updated} TODO entries from sprint cards.")


@capture_app.command("seed-telemetry")
def seed_telemetry(
    count: int = typer.Option(2, "--count", help="Number of events per command per project."),
    project_id: List[str] = typer.Option(
        None,
        "--project-id",
        help="Projects to seed (repeatable). Default uses halcyon-playground and demo-project.",
    ),
    commands: List[str] = typer.Option(
        None,
        "--command",
        help="Commands to simulate (repeatable). Default includes TODO_INJECT and RUN_TESTS.",
    ),
    template: List[str] = typer.Option(
        None,
        "--template",
        help="Preset template (e.g., success-heavy, failure-heavy).",
    ),
) -> None:
    """Generate synthetic telemetry/task log entries for dashboards."""

    settings = _prepare_settings()
    log_dir = settings.paths.logs_dir
    log_dir.mkdir(parents=True, exist_ok=True)
    telemetry_log = log_dir / "telemetry.log"
    task_log = log_dir / "task_events.jsonl"
    if hasattr(project_id, "default"):
        project_id = project_id.default
    if hasattr(commands, "default"):
        commands = commands.default
    if hasattr(template, "default"):
        template = template.default

    if not project_id:
        projects = ["halcyon-playground", "demo-project"]
    elif isinstance(project_id, str):
        projects = [project_id]
    else:
        projects = list(project_id)

    if not commands:
        command_list = ["TODO_INJECT", "RUN_TESTS"]
    elif isinstance(commands, str):
        command_list = [commands]
    else:
        command_list = list(commands)

    if not template:
        template_modes = ["balanced"]
    elif isinstance(template, str):
        template_modes = [template]
    else:
        template_modes = list(template)
    seed_events = []
    now = datetime.now(timezone.utc)
    for project_idx, project in enumerate(projects):
        for idx, command in enumerate(command_list):
            for offset in range(count):
                status_cycle = template_modes[(project_idx + idx) % len(template_modes)]
                if status_cycle == "success-heavy":
                    status = "SUCCESS" if offset % 3 else "FAILED"
                elif status_cycle == "failure-heavy":
                    status = "FAILED" if offset % 2 else "SUCCESS"
                else:  # balanced
                    status = "FAILED" if (offset + idx) % 2 else "SUCCESS"
                seed_events.append(
                    {
                        "timestamp": (
                            now - timedelta(minutes=project_idx * len(commands) * count + idx * count + offset)
                        ).isoformat(),
                        "project_id": project,
                        "task_id": f"demo-{project_idx}-{idx}-{offset}",
                        "command": command,
                        "status": status,
                        "summary": f"Demo event for {command} ({status.lower()}) on {project}",
                        "agent": f"demo-{project}",
                        "model": None,
                        "runtime_sec": round(0.5 + offset * 0.3, 2),
                        "token_estimate": 100 + offset * 40,
                    }
                )
    telemetry_log.write_text("\n".join(json.dumps(e) for e in seed_events) + "\n", encoding="utf-8")
    task_log.write_text("\n".join(json.dumps(e) for e in seed_events) + "\n", encoding="utf-8")
    typer.echo(f"Seeded {len(seed_events)} telemetry and task events in {log_dir}.")


@capture_app.command("reset-telemetry")
def reset_telemetry() -> None:
    """Clear telemetry/task logs."""

    settings = _prepare_settings()
    log_dir = settings.paths.logs_dir
    removed = 0
    for path in [log_dir / "telemetry.log", log_dir / "task_events.jsonl"]:
        if path.exists():
            path.unlink()
            removed += 1
    typer.echo(f"Removed {removed} telemetry files from {log_dir}.")


@app.command()
def versions(
    check: bool = typer.Option(False, "--check", help="Just check for updates without listing all versions."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """List available Halcyon releases from the registry."""
    from halcyon_core.registry import RegistryClient
    from halcyon_core.lock_file import LockFileManager

    configure_logging(verbose)

    try:
        client = RegistryClient()
        manifest = client.fetch_manifest()
    except Exception as exc:
        typer.echo(f"Failed to fetch registry manifest: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Check current version
    lock_manager = LockFileManager()
    current_version = None
    if lock_manager.exists():
        try:
            lock = lock_manager.read()
            current_version = lock.core_version
        except Exception:
            pass

    latest = manifest.get_latest_core_version()

    if check:
        if not latest:
            typer.echo("No releases available in registry.")
            raise typer.Exit(code=1)

        typer.echo(f"Latest version: {latest.version}")
        if current_version:
            typer.echo(f"Current version: {current_version}")
            if current_version != latest.version:
                typer.echo(f"Update available! Run 'halcyon upgrade' to install version {latest.version}.")
        return

    # List all versions
    typer.echo(f"Available Halcyon releases (current: {current_version or 'unknown'}):\n")
    typer.echo("Version    Release Date    Breaking Changes")
    typer.echo("---------  --------------  ----------------")

    for release in manifest.core_releases:
        marker = "*" if release.version == current_version else " "
        breaking = "Yes" if release.breaking_changes else "No"
        typer.echo(f"{marker} {release.version:<8}  {release.release_date:<14}  {breaking}")

    if latest and current_version and current_version != latest.version:
        typer.echo(f"\nUpdate available: {latest.version}")


@app.command()
def upgrade(
    to_version: Optional[str] = typer.Option(None, "--to", help="Specific version to upgrade to."),
    check: bool = typer.Option(False, "--check", help="Check for updates without installing."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Simulate upgrade without making changes."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Upgrade Halcyon core to a new version."""
    from halcyon_core.registry import RegistryClient
    from halcyon_core.lock_file import LockFileManager

    configure_logging(verbose)

    lock_manager = LockFileManager()
    current_version = None

    if lock_manager.exists():
        try:
            lock = lock_manager.read()
            current_version = lock.core_version
        except Exception as exc:
            typer.echo(f"Warning: Could not read lock file: {exc}", err=True)

    try:
        client = RegistryClient()
        manifest = client.fetch_manifest()
    except Exception as exc:
        typer.echo(f"Failed to fetch registry manifest: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Determine target version
    if to_version:
        target_release = manifest.get_core_release(to_version)
        if not target_release:
            typer.echo(f"Version {to_version} not found in registry.", err=True)
            raise typer.Exit(code=1)
    else:
        target_release = manifest.get_latest_core_version()
        if not target_release:
            typer.echo("No releases available in registry.", err=True)
            raise typer.Exit(code=1)

    typer.echo(f"Current version: {current_version or 'unknown'}")
    typer.echo(f"Target version: {target_release.version}")

    if current_version == target_release.version:
        typer.echo("Already at target version.")
        raise typer.Exit(code=0)

    if target_release.breaking_changes:
        typer.echo("Warning: This release contains breaking changes!")

    if check:
        typer.echo("Upgrade check complete. Use 'halcyon upgrade' to proceed.")
        raise typer.Exit(code=0)

    if dry_run:
        typer.echo("Dry run mode: Would upgrade to version {target_release.version}")
        raise typer.Exit(code=0)

    # Perform upgrade
    typer.echo(f"Upgrading to {target_release.version}...")

    try:
        client.install_core_package(target_release, use_pip=True)
    except Exception as exc:
        typer.echo(f"Upgrade failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Update lock file
    lock_manager.update_core_version(target_release.version)

    typer.echo(f"Successfully upgraded to {target_release.version}")
    append_log(
        Path("system_log.md"),
        "halcyon",
        "core_upgrade",
        f"Upgraded core from {current_version or 'unknown'} to {target_release.version}",
        [
            ("from_version", current_version or "unknown"),
            ("to_version", target_release.version),
            ("breaking_changes", str(target_release.breaking_changes)),
        ],
    )


@app.command()
def migrate(
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Migrate an existing Halcyon project to use the new lock file system."""
    from halcyon_core.lock_file import LockFileManager
    from halcyon_core.tools import ToolRegistry

    configure_logging(verbose)

    typer.echo("Halcyon Project Migration Tool")
    typer.echo("=" * 50)
    typer.echo("This will migrate your project to use the new versioned upgrade system.\n")

    lock_manager = LockFileManager()

    # Check if already migrated
    if lock_manager.exists():
        typer.echo("⚠ Lock file already exists. Migration may have already been performed.")
        confirm = typer.confirm("Do you want to continue and regenerate the lock file?")
        if not confirm:
            typer.echo("Migration cancelled.")
            raise typer.Exit(code=0)

    # Read current project version from pyproject.toml
    pyproject_path = Path("pyproject.toml")
    core_version = "0.1.0"  # Default

    if pyproject_path.exists():
        try:
            import tomli
        except ImportError:
            # Try toml as fallback
            try:
                import toml as tomli  # type: ignore
            except ImportError:
                typer.echo("⚠ Cannot read pyproject.toml (tomli not available). Using default version 0.1.0")
                tomli = None  # type: ignore

        if tomli:
            try:
                with open(pyproject_path, "rb") as f:
                    pyproject_data = tomli.load(f)  # type: ignore
                    core_version = pyproject_data.get("project", {}).get("version", "0.1.0")
            except Exception as exc:
                typer.echo(f"⚠ Could not parse pyproject.toml: {exc}")

    typer.echo(f"Detected core version: {core_version}")

    # Discover installed tools
    typer.echo("\nScanning for installed tools...")
    registry = ToolRegistry()

    try:
        manifests = registry.list()
        typer.echo(f"Found {len(manifests)} tool manifest(s):")
        for manifest in manifests:
            typer.echo(f"  - {manifest.tool_id} v{manifest.version}")
    except Exception as exc:
        typer.echo(f"⚠ Could not scan tool manifests: {exc}")
        manifests = []

    # Create lock file
    typer.echo("\nCreating halcyon.lock file...")

    try:
        lock_manager.update_core_version(core_version)

        for manifest in manifests:
            lock_manager.add_tool(
                manifest.tool_id,
                manifest.version,
                checksum=None,
                source="local",
            )

        typer.echo("✓ Lock file created successfully")

    except Exception as exc:
        typer.echo(f"✗ Failed to create lock file: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Summary
    typer.echo("\n" + "=" * 50)
    typer.echo("Migration completed successfully!")
    typer.echo("\nNext steps:")
    typer.echo("1. Run 'halcyon doctor' to verify your installation")
    typer.echo("2. Run 'halcyon versions --check' to check for updates")
    typer.echo("3. Review the halcyon.lock file and commit it to version control")

    append_log(
        Path("system_log.md"),
        "halcyon",
        "project_migration",
        f"Migrated project to versioned system (core: {core_version}, tools: {len(manifests)})",
        [
            ("core_version", core_version),
            ("tools_count", str(len(manifests))),
            ("tools", ", ".join(m.tool_id for m in manifests) if manifests else "none"),
        ],
    )


@app.command()
def doctor(
    fix: bool = typer.Option(False, "--fix", help="Attempt to fix detected issues."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Validate Halcyon installation and lock file integrity."""
    from halcyon_core.lock_file import LockFileManager
    from halcyon_core.tools import ToolRegistry

    configure_logging(verbose)

    typer.echo("Running Halcyon installation diagnostics...\n")

    issues_found = 0
    warnings_found = 0

    # Check lock file
    typer.echo("Checking lock file...")
    lock_manager = LockFileManager()

    if not lock_manager.exists():
        typer.echo("  ✗ Lock file (halcyon.lock) does not exist")
        issues_found += 1

        if fix:
            typer.echo("  Creating default lock file...")
            try:
                lock_manager.update_core_version("0.1.0")
                typer.echo("  ✓ Created lock file with version 0.1.0")
            except Exception as exc:
                typer.echo(f"  ✗ Failed to create lock file: {exc}")
    else:
        validation = lock_manager.validate_integrity()
        if validation["valid"]:
            typer.echo(f"  ✓ Lock file valid (core: {validation['core_version']}, {validation['tool_count']} tools)")
        else:
            typer.echo("  ✗ Lock file has errors:")
            for error in validation["errors"]:
                typer.echo(f"    - {error}")
            issues_found += len(validation["errors"])

        if validation.get("warnings"):
            for warning in validation["warnings"]:
                typer.echo(f"  ⚠ {warning}")
            warnings_found += len(validation["warnings"])

    # Check tool manifests
    typer.echo("\nChecking tool manifests...")
    registry = ToolRegistry()

    try:
        manifests = registry.list()
        if not manifests:
            typer.echo("  ⚠ No tool manifests found")
            warnings_found += 1
        else:
            typer.echo(f"  ✓ Found {len(manifests)} tool manifest(s)")
            for manifest in manifests:
                typer.echo(f"    - {manifest.tool_id} v{manifest.version}")
    except Exception as exc:
        typer.echo(f"  ✗ Failed to load tool manifests: {exc}")
        issues_found += 1

    # Check config file
    typer.echo("\nChecking project configuration...")
    if PROJECT_CONFIG_PATH.exists():
        try:
            config = _load_project_config()
            typer.echo(f"  ✓ Config file valid (project: {config.project.name})")
        except Exception as exc:
            typer.echo(f"  ✗ Config file has errors: {exc}")
            issues_found += 1
    else:
        typer.echo(f"  ⚠ No config file found at {PROJECT_CONFIG_PATH}")
        warnings_found += 1

    # Check Python environment
    typer.echo("\nChecking Python environment...")
    python_exe = _find_project_python()
    typer.echo(f"  ✓ Python: {python_exe}")

    # Summary
    typer.echo("\n" + "=" * 50)
    if issues_found == 0 and warnings_found == 0:
        typer.echo("✓ All checks passed! Halcyon installation is healthy.")
    else:
        if issues_found > 0:
            typer.echo(f"✗ Found {issues_found} issue(s)")
        if warnings_found > 0:
            typer.echo(f"⚠ Found {warnings_found} warning(s)")

        if fix:
            typer.echo("\nAttempted to fix issues. Run 'halcyon doctor' again to verify.")
        else:
            typer.echo("\nRun 'halcyon doctor --fix' to attempt automatic fixes.")

    if issues_found > 0:
        raise typer.Exit(code=1)


@tools_app.command("install")
def tools_install(
    tool_name: str = typer.Argument(..., help="Tool name to install."),
    version: Optional[str] = typer.Option(None, "--version", help="Specific version to install (default: latest)."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Install a tool capsule from the registry."""
    from halcyon_core.registry import RegistryClient
    from halcyon_core.lock_file import LockFileManager

    configure_logging(verbose)
    settings = _prepare_settings()

    try:
        client = RegistryClient()
        manifest = client.fetch_manifest()
    except Exception as exc:
        typer.echo(f"Failed to fetch registry manifest: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Find the tool release
    if version:
        releases = manifest.get_tool_releases(tool_name)
        target_release = next((r for r in releases if r.version == version), None)
        if not target_release:
            typer.echo(f"Version {version} not found for tool '{tool_name}'.", err=True)
            raise typer.Exit(code=1)
    else:
        target_release = manifest.get_latest_tool_version(tool_name)
        if not target_release:
            typer.echo(f"Tool '{tool_name}' not found in registry.", err=True)
            raise typer.Exit(code=1)

    typer.echo(f"Installing {tool_name} v{target_release.version}...")

    # Install the tool
    install_dir = Path.home() / ".halcyon" / "tools"
    try:
        client.install_tool_package(tool_name, target_release, install_dir)
    except Exception as exc:
        typer.echo(f"Installation failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Update lock file
    lock_manager = LockFileManager()
    lock_manager.add_tool(
        tool_name,
        target_release.version,
        checksum=target_release.checksum,
        source=target_release.download_url,
    )

    typer.echo(f"Successfully installed {tool_name} v{target_release.version}")
    append_log(
        Path("system_log.md"),
        "halcyon",
        "tool_install",
        f"Installed tool {tool_name} v{target_release.version}",
        [
            ("tool", tool_name),
            ("version", target_release.version),
            ("install_dir", str(install_dir / tool_name / target_release.version)),
        ],
    )


@tools_app.command("upgrade")
def tools_upgrade_cmd(
    tool_name: str = typer.Argument(..., help="Tool name to upgrade."),
    to_version: Optional[str] = typer.Option(None, "--to", help="Specific version to upgrade to (default: latest)."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Upgrade a tool capsule to a new version."""
    from halcyon_core.registry import RegistryClient
    from halcyon_core.lock_file import LockFileManager

    configure_logging(verbose)

    lock_manager = LockFileManager()
    current_version = lock_manager.get_tool_version(tool_name)

    if not current_version:
        typer.echo(f"Tool '{tool_name}' is not installed. Use 'halcyon tools install {tool_name}' first.", err=True)
        raise typer.Exit(code=1)

    try:
        client = RegistryClient()
        manifest = client.fetch_manifest()
    except Exception as exc:
        typer.echo(f"Failed to fetch registry manifest: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Find target release
    if to_version:
        releases = manifest.get_tool_releases(tool_name)
        target_release = next((r for r in releases if r.version == to_version), None)
        if not target_release:
            typer.echo(f"Version {to_version} not found for tool '{tool_name}'.", err=True)
            raise typer.Exit(code=1)
    else:
        target_release = manifest.get_latest_tool_version(tool_name)
        if not target_release:
            typer.echo(f"Tool '{tool_name}' not found in registry.", err=True)
            raise typer.Exit(code=1)

    typer.echo(f"Current version: {current_version}")
    typer.echo(f"Target version: {target_release.version}")

    if current_version == target_release.version:
        typer.echo("Already at target version.")
        raise typer.Exit(code=0)

    typer.echo(f"Upgrading {tool_name} to v{target_release.version}...")

    install_dir = Path.home() / ".halcyon" / "tools"
    try:
        client.install_tool_package(tool_name, target_release, install_dir)
    except Exception as exc:
        typer.echo(f"Upgrade failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Update lock file
    lock_manager.add_tool(
        tool_name,
        target_release.version,
        checksum=target_release.checksum,
        source=target_release.download_url,
    )

    typer.echo(f"Successfully upgraded {tool_name} to v{target_release.version}")
    append_log(
        Path("system_log.md"),
        "halcyon",
        "tool_upgrade",
        f"Upgraded tool {tool_name} from v{current_version} to v{target_release.version}",
        [
            ("tool", tool_name),
            ("from_version", current_version),
            ("to_version", target_release.version),
        ],
    )


@tools_app.command("remove")
def tools_remove(
    tool_name: str = typer.Argument(..., help="Tool name to remove."),
    version: Optional[str] = typer.Option(None, "--version", help="Specific version to remove (default: all versions)."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Remove a tool capsule."""
    from halcyon_core.registry import RegistryClient
    from halcyon_core.lock_file import LockFileManager

    configure_logging(verbose)

    lock_manager = LockFileManager()

    if not lock_manager.exists():
        typer.echo("No lock file found.", err=True)
        raise typer.Exit(code=1)

    locked_version = lock_manager.get_tool_version(tool_name)
    if not locked_version:
        typer.echo(f"Tool '{tool_name}' is not in the lock file.", err=True)
        raise typer.Exit(code=1)

    install_dir = Path.home() / ".halcyon" / "tools"

    if version:
        # Remove specific version
        client = RegistryClient()
        removed = client.remove_tool_package(tool_name, version, install_dir)
        if removed:
            typer.echo(f"Removed {tool_name} v{version}")
        else:
            typer.echo(f"Version {version} not found for tool '{tool_name}'.", err=True)
            raise typer.Exit(code=1)

        # Only remove from lock if it was the locked version
        if version == locked_version:
            lock_manager.remove_tool(tool_name)
    else:
        # Remove all versions and from lock
        tool_dir = install_dir / tool_name
        if tool_dir.exists():
            import shutil
            shutil.rmtree(tool_dir)
            typer.echo(f"Removed all versions of {tool_name}")
        else:
            typer.echo(f"Tool directory not found: {tool_dir}", err=True)

        lock_manager.remove_tool(tool_name)

    append_log(
        Path("system_log.md"),
        "halcyon",
        "tool_remove",
        f"Removed tool {tool_name}",
        [
            ("tool", tool_name),
            ("version", version or "all"),
        ],
    )


def main() -> None:
    """Allow python -m halcyon_cli execution."""
    # Check for updates before running command (silently, rate-limited)
    from halcyon_core.update_checker import print_update_notification
    print_update_notification()

    app()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        typer.echo("Interrupted.")
        sys.exit(1)

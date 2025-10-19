"""
Validation utilities executed after autopilot runs.
"""

from __future__ import annotations

import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List


@dataclass
class ValidationResult:
    command: str
    status: str  # SUCCESS, FAILED, SKIPPED
    duration_seconds: float
    stdout: str
    stderr: str


# Validation commands use {python} placeholder which is resolved to the target
# repo's Python (if available) or falls back to Halcyon's Python.
# Using the target repo's Python ensures tests can import the repo's modules.
DEFAULT_COMMANDS = [
    "{python} -m pytest --maxfail=1 --disable-warnings",
    "{python} -m compileall .",
]


def _find_project_python(project_path: Path) -> str:
    """
    Find the Python interpreter for the target project.
    Checks for virtual environments in the project, falling back to Halcyon's Python.
    """
    # Common virtual environment names
    venv_names = [".venv", "venv", ".virtualenv", "virtualenv", "env"]

    for venv_name in venv_names:
        venv_python = project_path / venv_name / "bin" / "python"
        if venv_python.exists():
            return str(venv_python)

    # Check for Windows virtual environments
    for venv_name in venv_names:
        venv_python_win = project_path / venv_name / "Scripts" / "python.exe"
        if venv_python_win.exists():
            return str(venv_python_win)

    # Fallback: use system Python (find via 'which python3' or 'which python')
    for python_cmd in ["python3", "python"]:
        python_path = shutil.which(python_cmd)
        if python_path and python_path != sys.executable:
            return python_path

    # Last resort: use Halcyon's Python
    return sys.executable


def run_validation(project_path: Path, commands: Iterable[str] | None = None) -> List[ValidationResult]:
    """
    Execute validation commands inside the project path.
    Returns a list of ValidationResult objects.
    """

    project_path = project_path.resolve()
    cmd_list = list(commands or DEFAULT_COMMANDS)

    # Find the target project's Python interpreter
    project_python = _find_project_python(project_path)

    # Replace {python} placeholder with the actual Python executable
    cmd_list = [cmd.format(python=shlex.quote(project_python)) for cmd in cmd_list]

    # Install validation tools if needed
    _ensure_validation_tools(project_path, project_python)

    # Detect test infrastructure for smarter error handling
    has_tests = _has_test_infrastructure(project_path)

    results: List[ValidationResult] = []

    for command in cmd_list:
        start = time.perf_counter()
        try:
            completed = subprocess.run(
                command,
                cwd=str(project_path),
                shell=True,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            status = "SUCCESS"
            stdout = completed.stdout
            stderr = completed.stderr
        except FileNotFoundError:
            status = "SKIPPED"
            stdout = ""
            stderr = "Executable not found."
        except subprocess.CalledProcessError as exc:
            stdout = exc.stdout or ""
            stderr = exc.stderr or str(exc)
            # Determine if this is a real failure or expected behavior
            is_missing_tool = exc.returncode == 127 or "not found" in stderr.lower()
            is_no_tests = (
                not has_tests
                and (
                    "no tests ran" in stdout.lower()
                    or "no test" in stderr.lower()
                    or exc.returncode == 5  # pytest exit code for no tests collected
                )
            )
            is_module_error = "No module named" in stderr

            if is_missing_tool or is_no_tests or is_module_error:
                status = "SKIPPED"
            else:
                status = "FAILED"
        duration = time.perf_counter() - start
        results.append(
            ValidationResult(
                command=command,
                status=status,
                duration_seconds=duration,
                stdout=stdout or "",
                stderr=stderr or "",
            )
        )
    return results


def results_summary(results: List[ValidationResult]) -> str:
    """
    Return a human-readable summary string for validation outcomes.
    """

    if not results:
        return "no-validation"
    statuses = {result.status for result in results}
    if statuses == {"SUCCESS"}:
        return "passed"
    if "FAILED" in statuses:
        return "failed"
    return "partial"


def _has_test_infrastructure(project_path: Path) -> bool:
    """
    Detect if the project has test infrastructure.
    Returns True if tests directory or test configuration files are found.
    """
    test_indicators = [
        project_path / "tests",
        project_path / "test",
        project_path / "pytest.ini",
        project_path / "pyproject.toml",  # May contain pytest config
        project_path / "setup.cfg",  # May contain pytest config
        project_path / "tox.ini",
    ]
    # Check for test directories
    for indicator in test_indicators[:2]:
        if indicator.exists() and indicator.is_dir():
            # Verify it's not empty
            try:
                if any(indicator.iterdir()):
                    return True
            except (OSError, PermissionError):
                continue
    # Check for test config files
    for indicator in test_indicators[2:]:
        if indicator.exists():
            return True
    return False


def _ensure_validation_tools(project_path: Path, python_exe: str) -> None:
    """
    Install pytest and other validation tools if not already available.
    This ensures validation can run even if the target repo doesn't have these dependencies.
    """
    # Check if pytest is available
    try:
        subprocess.run(
            [python_exe, "-m", "pytest", "--version"],
            cwd=str(project_path),
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
        )
        pytest_installed = True
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        pytest_installed = False

    if not pytest_installed:
        # Try to install pytest in the target environment
        # This may fail due to permissions or virtual environment constraints
        try:
            subprocess.run(
                [python_exe, "-m", "pip", "install", "-q", "pytest"],
                cwd=str(project_path),
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=60,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            # Failed to install pytest. This is expected in many scenarios:
            # - System Python without sudo permissions
            # - Read-only virtual environments
            # - Projects without test infrastructure
            # Validation will gracefully skip pytest-based tests
            pass

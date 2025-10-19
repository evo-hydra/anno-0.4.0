from pathlib import Path

from autopilot.validation import (
    DEFAULT_COMMANDS,
    _has_test_infrastructure,
    results_summary,
    run_validation,
)


def test_run_validation_success(tmp_path: Path, monkeypatch):
    project = tmp_path / "proj"
    project.mkdir()
    # Create test infrastructure so validation doesn't skip
    tests_dir = project / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_module.py").write_text("def test_sample():\n    assert True\n", encoding="utf-8")

    commands = ["{python} -c \"print('hello')\""]
    results = run_validation(project, commands)
    assert len(results) == 1
    assert results[0].status == "SUCCESS"
    assert "hello" in results[0].stdout
    assert results_summary(results) == "passed"


def test_run_validation_handles_missing_binary(tmp_path: Path):
    project = tmp_path / "proj"
    project.mkdir()
    commands = ["nonexistent-binary --flag"]
    results = run_validation(project, commands)
    assert results[0].status == "SKIPPED"
    assert results_summary(results) == "partial"


def test_results_summary_failure(tmp_path: Path):
    project = tmp_path / "proj"
    project.mkdir()
    # Create test infrastructure so failure isn't skipped
    tests_dir = project / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_example.py").write_text("def test_foo(): pass", encoding="utf-8")

    commands = ["{python} -c \"import sys; sys.exit(1)\""]
    results = run_validation(project, commands)
    assert results[0].status == "FAILED"
    assert results_summary(results) == "failed"


def test_has_test_infrastructure_detects_tests_directory(tmp_path: Path):
    """Test that _has_test_infrastructure detects a tests/ directory."""
    project = tmp_path / "proj"
    project.mkdir()

    # No test infrastructure yet
    assert not _has_test_infrastructure(project)

    # Add tests directory with a file
    tests_dir = project / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_example.py").write_text("def test_foo(): pass", encoding="utf-8")

    assert _has_test_infrastructure(project)


def test_has_test_infrastructure_detects_test_directory(tmp_path: Path):
    """Test that _has_test_infrastructure detects a test/ directory."""
    project = tmp_path / "proj"
    project.mkdir()

    test_dir = project / "test"
    test_dir.mkdir()
    (test_dir / "test_example.py").write_text("def test_foo(): pass", encoding="utf-8")

    assert _has_test_infrastructure(project)


def test_has_test_infrastructure_detects_pytest_ini(tmp_path: Path):
    """Test that _has_test_infrastructure detects pytest.ini."""
    project = tmp_path / "proj"
    project.mkdir()

    pytest_ini = project / "pytest.ini"
    pytest_ini.write_text("[pytest]\ntestpaths = tests", encoding="utf-8")

    assert _has_test_infrastructure(project)


def test_has_test_infrastructure_detects_pyproject_toml(tmp_path: Path):
    """Test that _has_test_infrastructure detects pyproject.toml."""
    project = tmp_path / "proj"
    project.mkdir()

    pyproject = project / "pyproject.toml"
    pyproject.write_text("[tool.pytest.ini_options]", encoding="utf-8")

    assert _has_test_infrastructure(project)


def test_has_test_infrastructure_ignores_empty_dirs(tmp_path: Path):
    """Test that empty test directories are not counted as infrastructure."""
    project = tmp_path / "proj"
    project.mkdir()

    # Create empty tests directory
    tests_dir = project / "tests"
    tests_dir.mkdir()

    # Empty directory should not be detected as test infrastructure
    assert not _has_test_infrastructure(project)


def test_validation_skips_missing_pytest(tmp_path: Path):
    """Test that validation gracefully skips when pytest is not available."""
    project = tmp_path / "proj"
    project.mkdir()

    # Use a Python command that will fail to find pytest
    commands = ["{python} -c \"import pytest\""]
    results = run_validation(project, commands)

    # Should be SKIPPED, not FAILED, due to module error handling
    assert results[0].status == "SKIPPED"


def test_validation_skips_no_tests_found(tmp_path: Path):
    """Test that validation skips when no tests are found (exit code 5)."""
    project = tmp_path / "proj"
    project.mkdir()

    # Project with no test infrastructure
    # Exit code 5 with no test infrastructure should be SKIPPED
    commands = ["{python} -c \"import sys; sys.exit(5)\""]  # Exit code 5 = no tests
    results = run_validation(project, commands)

    # When no test infrastructure exists, exit code 5 should be SKIPPED
    assert results[0].status == "SKIPPED"


def test_validation_preserves_real_failures(tmp_path: Path):
    """Test that real failures are not incorrectly marked as SKIPPED."""
    project = tmp_path / "proj"
    project.mkdir()

    # Create test infrastructure to indicate tests should exist
    tests_dir = project / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_example.py").write_text("def test_foo(): pass", encoding="utf-8")

    # Simulate a real failure (not exit code 5, 127, or module error)
    commands = ["{python} -c \"import sys; sys.exit(1)\""]
    results = run_validation(project, commands)

    # Should be FAILED, not SKIPPED, because exit code 1 is a real failure
    assert results[0].status == "FAILED"


def test_validation_handles_module_not_found_gracefully(tmp_path: Path):
    """Test that 'No module named' errors are handled gracefully."""
    project = tmp_path / "proj"
    project.mkdir()

    # Try to import a module that doesn't exist
    commands = ["{python} -c \"import nonexistent_module_xyz\""]
    results = run_validation(project, commands)

    # Should be SKIPPED due to module error detection
    assert results[0].status == "SKIPPED"
    assert "No module named" in results[0].stderr

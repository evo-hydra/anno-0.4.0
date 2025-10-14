# Halcyon Upgrade System Guide

This guide explains how to use Halcyon's versioned upgrade system introduced in version 0.2.0.

## Overview

Halcyon now operates as a versioned, upgradeable platform rather than embedded code that you modify directly. This allows you to:

- Install Halcyon core as a Python package via `pip`
- Upgrade to new versions without touching core code
- Install tool capsules from a central registry
- Track versions with a lock file for reproducibility
- Keep projects separate from Halcyon core

## Key Concepts

### 1. Lock File (`halcyon.lock`)

The `halcyon.lock` file tracks your installed versions:

```yaml
core_version: 0.1.0
tools:
  anno:
    version: '1.0.0'
    checksum: abc123...
    installed_at: '2025-10-14T10:00:00+00:00'
    source: https://registry.halcyon.org/anno-1.0.0.tar.gz
last_upgrade_at: '2025-10-14T10:00:00+00:00'
registry_url: https://registry.halcyon.org/manifest.json
```

**Important:** Commit this file to version control to ensure reproducible builds.

### 2. Registry

The registry is a JSON manifest hosted at a configurable URL (default: `HALCYON_REGISTRY_URL` environment variable). It contains:

- Available core releases
- Available tool releases
- Download URLs
- Checksums for verification
- Changelog information

### 3. Tool Capsules

Tools are packaged as self-contained capsules installed to `~/.halcyon/tools/`. Each tool can have multiple versions installed, with a symlink pointing to the active version.

## Commands

### Check for Updates

```bash
halcyon versions --check
```

### List All Available Versions

```bash
halcyon versions
```

### Upgrade Core

```bash
# Upgrade to latest version
halcyon upgrade

# Upgrade to specific version
halcyon upgrade --to 0.2.0

# Check what would be upgraded (dry run)
halcyon upgrade --check
```

### Manage Tools

```bash
# List installed tools
halcyon tools list

# Install a tool
halcyon tools install anno

# Install specific version
halcyon tools install anno --version 1.1.0

# Upgrade a tool
halcyon tools upgrade anno

# Remove a tool
halcyon tools remove anno
```

### Validate Installation

```bash
# Run diagnostics
halcyon doctor

# Attempt to fix issues
halcyon doctor --fix
```

## Migration from Embedded Setup

If you have an existing Halcyon project using the embedded setup, use the migration tool:

```bash
halcyon migrate
```

This will:
1. Detect your current version from `pyproject.toml`
2. Scan for installed tools
3. Create a `halcyon.lock` file
4. Preserve your project-specific configuration

## Project Footprint

After migration, your project directory contains:

**Committed to version control:**
- `.halcyon_config.yaml` - Project-specific settings
- `halcyon.lock` - Version lock file
- `playbooks/`, `wiki/`, `sprint_cards/` - Your project artifacts
- `docs/`, `tests/` - Project documentation and tests

**Not committed:**
- `.venv/` - Python virtual environment
- `.halcyon/` - Runtime cache and state
- Core Halcyon code (installed via pip)

## Registry Setup

### Using the Default Registry

Set the registry URL via environment variable:

```bash
export HALCYON_REGISTRY_URL=https://registry.halcyon.org/manifest.json
```

### Self-Hosted Registry

You can host your own registry manifest on:
- GitHub Pages
- S3 bucket with public access
- Any HTTP server

Example manifest structure: See `docs/mock_registry_manifest.json`

## Best Practices

1. **Always commit `halcyon.lock`** - Ensures reproducible builds across team members
2. **Pin versions in production** - Don't use `--to latest` in production deployments
3. **Test upgrades** - Use `--check` and `--dry-run` flags before upgrading
4. **Run `halcyon doctor` after upgrades** - Verify installation integrity
5. **Keep tools separate** - Don't modify tool code directly; use the upgrade system

## Troubleshooting

### Lock file is missing or corrupted

```bash
halcyon doctor --fix
```

Or regenerate manually:

```bash
halcyon migrate
```

### Can't connect to registry

1. Check `HALCYON_REGISTRY_URL` is set correctly
2. Verify network connectivity
3. Use a self-hosted registry if default is unavailable

### Tool version mismatch

```bash
# Remove and reinstall the tool
halcyon tools remove anno
halcyon tools install anno
```

### Permission errors during upgrade

Ensure you have write access to:
- Virtual environment directory (`.venv/`)
- Tool installation directory (`~/.halcyon/tools/`)
- Lock file (`halcyon.lock`)

## Advanced Usage

### Custom Tool Installation Location

```bash
export HALCYON_TOOL_ROOT=~/.local/halcyon/tools
```

### Offline Installation

1. Download packages manually
2. Update lock file with local paths
3. Point `source` to local file paths in lock file

### Rollback to Previous Version

```bash
# Check version history
halcyon versions

# Downgrade to specific version
halcyon upgrade --to 0.1.0
```

## Security

### Package Verification

All packages are verified using SHA256 checksums from the registry manifest. If a checksum doesn't match, the installation will fail.

### Registry Trust

Only use registries you trust. The registry URL can point to malicious packages.

### Lock File Integrity

The `halcyon doctor` command validates:
- Lock file format
- Version consistency
- Checksum integrity (when available)

## Related Documentation

- [Main README](../README.md)
- [Cheat Sheet](../HALCYON_LAUNCHPAD_CHEAT_SHEET.md)
- [Tool Development Guide](tool_capsule_development.md)

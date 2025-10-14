# Automatic Update Check

## Overview

Halcyon now includes an automatic update checker that notifies you when new versions are available, similar to how Claude Code and Codex work.

## How It Works

### 1. Automatic Checking

Every time you run a Halcyon command, the system automatically checks for updates in the background:

```bash
halcyon doctor
```

If an update is available, you'll see:

```
⚠ Update available! Halcyon 0.2.0 is available (current: 0.1.0)
  Run 'halcyon upgrade' to update.
```

If the release contains breaking changes:

```
⚠ Update available! Halcyon 0.3.0 is available (current: 0.2.0)
  Run 'halcyon upgrade' to update.
  ⚠ This release contains breaking changes!
```

### 2. Rate Limiting

The update check is rate-limited to avoid excessive network requests:
- Checks once per 24 hours maximum
- Cache stored in `~/.halcyon/last_update_check.json`
- Silent failures don't disrupt your workflow

### 3. Manual Checking

You can force an immediate check anytime:

```bash
halcyon versions --check
```

This bypasses the 24-hour rate limit.

## Implementation Details

### Files

- **`halcyon_core/update_checker.py`** - Update checking logic
- **`halcyon_cli.py`** - Integrated into `main()` function
- **`~/.halcyon/last_update_check.json`** - Tracks last check time

### Functions

```python
def should_check_for_updates() -> bool:
    """Check if 24 hours have passed since last check."""

def print_update_notification() -> None:
    """Main entry point - checks and prints notification."""

def check_for_updates_silent() -> Optional[str]:
    """Check for updates without printing."""

def force_check_for_updates() -> Optional[str]:
    """Bypass cache and check immediately."""
```

### Integration

The update check runs automatically in `halcyon_cli.py`:

```python
def main() -> None:
    """Allow python -m halcyon_cli execution."""
    # Check for updates before running command (silently, rate-limited)
    from halcyon_core.update_checker import print_update_notification
    print_update_notification()

    app()
```

## Configuration

### Registry URL

Set the registry URL via environment variable:

```bash
export HALCYON_REGISTRY_URL=https://registry.halcyon.org/manifest.json
```

For testing with the mock registry:

```bash
export HALCYON_REGISTRY_URL=file://$(pwd)/docs/mock_registry_manifest.json
```

### Disable Update Checks

To disable automatic update checks, you can:

1. Set an invalid registry URL
2. Block network access to the registry
3. Remove the update check call from `main()` (not recommended)

## Benefits

1. **Stay Current** - Know immediately when updates are available
2. **Non-Intrusive** - Silent background check, only shows if update found
3. **Rate-Limited** - Doesn't slow down your workflow
4. **Breaking Changes** - Warns you about potentially disruptive updates
5. **Like Claude Code** - Familiar UX for users of other AI tools

## Example Workflow

```bash
# Monday morning - first Halcyon command of the day
$ halcyon doctor

⚠ Update available! Halcyon 0.2.0 is available (current: 0.1.0)
  Run 'halcyon upgrade' to update.

Running Halcyon installation diagnostics...
...

# Later that day - no notification (24 hour window)
$ halcyon tools list
Tool ID        Version   Status
-------------  --------  --------
anno           1.0.0     registered

# Decide to upgrade
$ halcyon upgrade
Current version: 0.1.0
Target version: 0.2.0
Upgrading to 0.2.0...
Successfully upgraded to 0.2.0

# Next command - you're up to date!
$ halcyon versions --check
Latest version: 0.2.0
Current version: 0.2.0
```

## Comparison with Other Tools

| Feature | Halcyon | Claude Code | Codex |
|---------|---------|-------------|-------|
| Auto-check on start | ✅ | ✅ | ✅ |
| Rate-limited | ✅ (24h) | ✅ | ✅ |
| Manual check | ✅ | ✅ | ✅ |
| Breaking change warnings | ✅ | ❌ | ❌ |
| Silent failures | ✅ | ✅ | ✅ |
| Lock file tracking | ✅ | ❌ | ❌ |

## Troubleshooting

### Update check not working

1. Check registry URL: `echo $HALCYON_REGISTRY_URL`
2. Verify network connectivity to registry
3. Check last update check time: `cat ~/.halcyon/last_update_check.json`
4. Force a check: `halcyon versions --check`

### False update notifications

1. Verify lock file is correct: `cat halcyon.lock`
2. Run `halcyon doctor` to validate installation
3. Manually check registry manifest for available versions

### Want to see update checks more frequently

The 24-hour interval is hardcoded in `halcyon_core/update_checker.py`:

```python
UPDATE_CHECK_INTERVAL_HOURS = 24  # Change this value
```

You can modify this value, but shorter intervals may impact performance.

## Future Enhancements

- [ ] Add update notifications to `halcyon up` startup output
- [ ] Show changelog summary in notification
- [ ] Add "skip this version" option
- [ ] Desktop notifications (optional)
- [ ] Email alerts for critical updates (enterprise)
- [ ] Auto-upgrade option with safety checks

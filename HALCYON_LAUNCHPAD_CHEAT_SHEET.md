# 🚀 HALCYON LAUNCHPAD (STARTER CHEAT SHEET)

Hi future-me! Halcyon is now a **versioned, upgradeable platform**. You install it once and upgrade it easily without touching core code.

---

## 1. Quick Reality Check
- ✅ Python 3.11+ installed
- ✅ Node 18+ installed (for tool capsules like Anno)
- ✅ `halcyon.lock` file in your project (tracks versions)

---

## 2. First-Time Installation

### Option A: Install from Package (Recommended)
```bash
python3 -m venv .venv && \
source .venv/bin/activate && \
pip install halcyon
```

### Option B: Install from Local Source (Development)
```bash
python3 -m venv .venv && \
source .venv/bin/activate && \
pip install -e .
```

Then initialize your project:
```bash
halcyon migrate    # Creates halcyon.lock
halcyon doctor     # Validates installation
```

---

## 3. Keeping Halcyon Up to Date

Halcyon automatically checks for updates when you run commands. You'll see:
```
⚠ Update available! Halcyon 0.2.0 is available (current: 0.1.0)
  Run 'halcyon upgrade' to update.
```

### Quick Upgrade Commands
```bash
halcyon versions --check    # Check for updates
halcyon upgrade             # Upgrade to latest version
halcyon upgrade --to 0.2.0  # Upgrade to specific version
```

Your `halcyon.lock` file ensures everyone on your team uses the same versions

---

## 4. Managing Tool Capsules

Tools (like Anno) are now installed as separate packages:

```bash
halcyon tools list                    # See installed tools
halcyon tools install anno            # Install Anno from registry
halcyon tools upgrade anno            # Upgrade to latest version
halcyon tools activate anno --dry-run # Activate (dry run)
halcyon tools health anno             # Check health
```

Tools are installed to `~/.halcyon/tools/` and shared across projects!

---

## 5. Essential Daily Commands
- `halcyon doctor` – validate installation and check for issues
- `halcyon versions --check` – check if updates are available
- `halcyon up` – boot the core service (heartbeat + adapter channel)
- `halcyon todos sync` – re-scan sprint cards whenever you add new ones
- `halcyon coverage check` – enforce the coverage gate before commits
- `halcyon tools list` – see which capsules are installed

---

## 6. ADHD-Friendly Benchmarks
- 🔄 Start of day? `halcyon versions --check` (auto-checks for updates)
- 🧠 Brain says new sprint? Drop Markdown under `sprint_cards/` → `halcyon todos sync`
- 🛠️ Need research? `halcyon tools install anno` then `halcyon tools activate anno`
- 🧪 Safety check? `halcyon doctor` + `halcyon coverage check`
- 📚 Capture decisions? `dev_notes.md` is the canonical brain dump (one-liners welcome)
- 🔧 Something broken? `halcyon doctor --fix` will attempt repairs

---

## 7. When You're Ready to Ship
1. Run the tests (`pytest`, `npm run test:coverage`, etc.)
2. Check `todo_digest.md` to confirm the sprint items you touched are marked "Done"
3. Peek at `system_log.md` for the FDMC audit trail (no unexpected blanks)
4. **Commit `halcyon.lock`** to ensure reproducible builds for your team
5. Commit like: `[fdmc][halcyon] upgrade to v0.2.0`

---

## 🆕 New in v0.2.0: Upgrade System
- No more vendored code! Install Halcyon as a package
- Automatic update checks (like Claude Code and Codex)
- Lock file ensures version consistency
- Tool capsules install to shared directory
- Full upgrade documentation: `docs/UPGRADE_GUIDE.md`

---

You're set! Breathe, hydrate, and go make something awesome. 💡✨

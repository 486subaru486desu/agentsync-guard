# Contributing to agentsync-guard

Thanks for contributing! Bug reports, new AI assistant rule target presets, privacy detection improvements, and Windows/macOS/Linux edge-case fixes are all welcome.

## Development Setup

```bash
uv venv
uv pip install -e ".[dev]"
uv run pytest
uv run ruff check src tests
```

## Guidelines

- **Never commit real secrets or personal paths** in code, docs, or tests. Construct synthetic test tokens dynamically (for example, `"sk-" + "proj-" + ...`) so scanners do not mistake test fixtures for leaked credentials.
- Preserve UTF-8 handling (`encoding="utf-8"`) and cross-platform path behavior (`pathlib.Path`).
- Keep terminal output ASCII-safe so Windows CP936/GBK consoles never crash.
- Add or update tests in `tests/` for every behavior change.

## Good First Contributions

- Additional built-in presets (`.github/copilot-instructions.md`, `.windsurfrules`, `.cursor/rules/*.mdc`).
- More secret patterns paired with placeholder false-positive tests.
- Documentation improvements and terminal usage examples.

## Summary

Describe what changed and why. Link related issues (e.g. `Closes #12`).

## Checklist

- [ ] No real API keys, tokens, private emails, or machine-specific paths were committed.
- [ ] Synthetic test secrets/paths are constructed dynamically.
- [ ] `ruff check src tests` passes.
- [ ] `pytest` passes.
- [ ] `agentsync-guard audit --all --no-history --strict` passes.
- [ ] Docs (`README.md` / `README.zh-CN.md` / `CHANGELOG.md`) updated if behavior changed.

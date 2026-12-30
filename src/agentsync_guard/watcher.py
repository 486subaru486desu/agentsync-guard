"""Dependency-free polling watcher that auto-runs privacy-gated rule syncs on change."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from pathlib import Path

from agentsync_guard.config import AppConfig, ConfigError, resolve_safe_relative_path
from agentsync_guard.rules import discover_includes


def _collect_watched_files(root: Path, config: AppConfig) -> list[Path]:
    paths = discover_includes(root, config)
    if config.config_path is not None and config.config_path.is_file():
        paths.add(config.config_path.resolve())
    try:
        src = resolve_safe_relative_path(root, config.source, "source")
        if src.is_file():
            paths.add(src)
    except ConfigError:
        pass
    for target in config.targets:
        if target.extra_file:
            try:
                extra = resolve_safe_relative_path(
                    root, target.extra_file, f"targets.{target.name}.extra_file"
                )
                if extra.is_file():
                    paths.add(extra)
            except ConfigError:
                continue
    rules_dir = root / ".agents" / "rules.d"
    if rules_dir.is_dir():
        for item in rules_dir.rglob("*.md"):
            resolved = item.resolve()
            if resolved.is_relative_to(root) and resolved.is_file():
                paths.add(resolved)
    return sorted(paths)


def compute_watch_snapshot(root: Path, config: AppConfig) -> dict[str, str]:
    """Return a mapping of watched file path to content SHA-256 hex digest."""
    snapshot: dict[str, str] = {}
    for file_path in _collect_watched_files(root.resolve(), config):
        try:
            digest = hashlib.sha256(file_path.read_bytes()).hexdigest()[:16]
        except OSError:
            continue
        snapshot[str(file_path)] = digest
    return snapshot


def watch_loop(
    root: Path,
    load_config_fn: Callable[[], AppConfig],
    on_change: Callable[[AppConfig, list[str]], None],
    *,
    interval: float = 0.75,
    max_cycles: int | None = None,
) -> int:
    """Poll rule source files and invoke ``on_change`` whenever content changes.

    Returns the number of sync cycles triggered.
    """
    if interval <= 0:
        raise ValueError("Watch interval must be greater than zero.")

    root_resolved = root.resolve()
    config = load_config_fn()
    last_snapshot = compute_watch_snapshot(root_resolved, config)
    triggered = 0
    cycles = 0

    try:
        while max_cycles is None or cycles < max_cycles:
            time.sleep(interval)
            cycles += 1
            try:
                config = load_config_fn()
            except ConfigError:
                # Ignore transient half-written YAML while user is saving.
                continue
            current = compute_watch_snapshot(root_resolved, config)
            if current != last_snapshot:
                changed_keys = sorted(
                    k
                    for k in set(current) | set(last_snapshot)
                    if current.get(k) != last_snapshot.get(k)
                )
                changed_rel: list[str] = []
                for key in changed_keys:
                    try:
                        changed_rel.append(Path(key).resolve().relative_to(root_resolved).as_posix())
                    except ValueError:
                        changed_rel.append(key)
                last_snapshot = current
                on_change(config, changed_rel)
                triggered += 1
    except KeyboardInterrupt:
        pass
    return triggered

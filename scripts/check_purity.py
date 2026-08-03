#!/usr/bin/env python3
"""Reject nondeterministic or external inputs in every suite Python module.

Imports of project helpers are allowed because they are statically scanned as
part of the same suite tree.  A module named ``timeutil`` may import datetime's
deterministic parsing/arithmetic types, while calls to the live clock remain
forbidden.  Standard-library time-zone databases are not allowed: ZoneInfo
makes output depend on the host tzdata version.
"""

import argparse
import ast
import sys
from pathlib import Path

FORBIDDEN_IMPORTS = {
    "datetime", "os", "pathlib", "random", "secrets", "socket", "subprocess",
    "time", "urllib", "requests", "httpx", "zoneinfo",
}
FORBIDDEN_CALLS = {
    "open", "eval", "exec", "compile", "input", "breakpoint",
    "datetime.now", "datetime.utcnow", "date.today", "time.time", "time.monotonic",
    "os.getenv", "os.putenv", "os.chdir", "os.listdir", "os.scandir", "os.walk",
    "Path.open", "Path.read_text", "Path.read_bytes", "Path.write_text", "Path.write_bytes",
}


def is_pure_module(path: Path) -> bool:
    return path.suffix == ".py" and ("suites" in path.parts or path.stem in {"engine", "generator", "generators"})


def _name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def check_file(path: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_text(), filename=str(path))
    except (OSError, SyntaxError) as exc:
        return [f"{path}: {exc}"]
    violations: list[str] = []
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                root = item.name.split(".")[0]
                aliases[item.asname or root] = item.name
                if root in FORBIDDEN_IMPORTS:
                    violations.append(f"{path}:{node.lineno}: forbidden import {item.name}")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            for item in node.names:
                aliases[item.asname or item.name] = f"{node.module}.{item.name}"
            if root in FORBIDDEN_IMPORTS and not (root == "datetime" and path.stem == "timeutil"):
                violations.append(f"{path}:{node.lineno}: forbidden import {node.module}")
        elif isinstance(node, ast.Call):
            name = _name(node.func)
            parts = name.split(".")
            resolved = ".".join([aliases.get(parts[0], parts[0]), *parts[1:]])
            if name in FORBIDDEN_CALLS or resolved in FORBIDDEN_CALLS:
                violations.append(f"{path}:{node.lineno}: forbidden call {name}")
        elif isinstance(node, ast.Attribute) and _name(node).startswith("os.environ"):
            violations.append(f"{path}:{node.lineno}: forbidden environment access {_name(node)}")
    return violations


def discover(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if path.is_file() and is_pure_module(path):
            files.append(path)
        elif path.is_dir():
            files.extend(candidate for candidate in path.rglob("*.py") if is_pure_module(candidate))
    return sorted(set(files))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="*", type=Path, default=[Path("packages/suites")])
    args = parser.parse_args(argv)
    violations = [message for path in discover(args.paths) for message in check_file(path)]
    if violations:
        print("\n".join(violations), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

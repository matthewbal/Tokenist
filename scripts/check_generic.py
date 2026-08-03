"""Reject content-dependent factor logic in interface factor-pass modules."""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = tuple(sorted((ROOT / "packages/interface").glob("*.py")))
FORBIDDEN_NAMES = {"seed", "task", "task_text", "content"}


def violations(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if any(module == "packages.suites" or module.startswith("packages.suites.") for module in modules):
                found.append(f"{path}:{node.lineno}: suites import")
        if isinstance(node, (ast.If, ast.IfExp, ast.Match)):
            subject = node.test if hasattr(node, "test") else node.subject
            names = {item.id for item in ast.walk(subject) if isinstance(item, ast.Name)}
            attrs = {item.attr for item in ast.walk(subject) if isinstance(item, ast.Attribute)}
            bad = (names | attrs) & ({"suite_id"} | FORBIDDEN_NAMES)
            if bad:
                found.append(f"{path}:{node.lineno}: branches on {sorted(bad)}")
    return found


def main() -> int:
    found = [item for path in TARGETS for item in violations(path)]
    if found:
        print("\n".join(found))
        return 1
    print("genericity check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

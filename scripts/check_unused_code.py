"""Fail when an actor defines a class, function, method or property that nothing in that actor uses.

Vulture scans each actor directory on its own, because each actor builds as its own
Docker image: a caller with the same name in another actor cannot reach the code.
Tests and conftest.py count as callers, but their own definitions are not reported,
because pytest calls fixtures and hooks by name.
Methods and properties of a class that inherits from a class defined outside the actor
are not reported, because the base class may call them by name. Examples are the
html.parser.HTMLParser callbacks such as handle_data and unknown_decl.
Ruff already reports unused imports and local variables. Dataclass fields and
module constants are not checked, because asdict() and schema tests read them.

Usage, from the repository root: python scripts/check_unused_code.py [actor-dir ...]
To keep code that is only called by name, add `# noqa: V105` (method),
`# noqa: V103` (function), `# noqa: V102` (class) or `# noqa: V106` (property) to its def line.
"""

import ast
import os
import sys
from pathlib import Path

from vulture import Vulture

ROOT = Path(__file__).resolve().parent.parent
REPORTED = {"class", "function", "method", "property"}
MEMBERS = {"method", "property"}
SKIPPED_DIRS = {".venv", "venv", "storage", "__pycache__"}
EXCLUDE = [f"*/{name}/*" for name in sorted(SKIPPED_DIRS)]


def is_test_code(path: Path, actor: Path) -> bool:
    relative = path.relative_to(actor)
    return relative.parts[0] == "tests" or relative.name == "conftest.py"


def base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def class_spans(actor: Path) -> tuple[dict[Path, list[tuple[int, int, str]]], set[str]]:
    """Map each file to its class line spans, and name the classes with a base from outside the actor."""
    spans: dict[Path, list[tuple[int, int, str]]] = {}
    bases: dict[str, set[str]] = {}
    for path in actor.rglob("*.py"):
        if SKIPPED_DIRS.intersection(path.relative_to(actor).parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue  # vulture reports the parse error
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                spans.setdefault(path.resolve(), []).append((node.lineno, node.end_lineno or node.lineno, node.name))
                bases.setdefault(node.name, set()).update(base_name(b) for b in node.bases)
    external: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, parents in bases.items():
            if name not in external and any(p not in bases or p in external for p in parents if p != "object"):
                external.add(name)
                changed = True
    return spans, external


def owning_class(spans: list[tuple[int, int, str]], line: int) -> str:
    inside = [span for span in spans if span[0] < line <= span[1]]
    return max(inside)[2] if inside else ""  # the innermost class starts last


def check(actor: Path) -> tuple[list[str], bool]:
    vulture = Vulture()
    vulture.scavenge([str(actor)], exclude=EXCLUDE)
    spans, external = class_spans(actor)
    unused = []
    for item in vulture.get_unused_code():
        path = Path(item.filename).resolve()
        if item.typ not in REPORTED or is_test_code(path, actor):
            continue
        if item.typ in MEMBERS and owning_class(spans.get(path, []), item.first_lineno) in external:
            continue
        unused.append(f"{os.path.relpath(item.filename)}:{item.first_lineno}: {item.message}")
    return unused, vulture.exit_code == 1  # 1 means a file could not be parsed


def main(args: list[str]) -> int:
    actors = [Path(a).resolve() for a in args] or sorted(p.parent for p in ROOT.glob("*/.actor"))
    if not actors:
        print("No actor directories found: expected <actor>/.actor", file=sys.stderr)
        return 2
    found = parse_failed = False
    for actor in actors:
        unused, parse_error = check(actor)
        for line in unused:
            print(line)
        found = found or bool(unused)
        parse_failed = parse_failed or parse_error
    if parse_failed:
        print("A file could not be parsed. Fix the syntax error reported above.", file=sys.stderr)
    if found:
        print("Unused code found. Delete it, or mark code that is called by name with # noqa.", file=sys.stderr)
    return 1 if found or parse_failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

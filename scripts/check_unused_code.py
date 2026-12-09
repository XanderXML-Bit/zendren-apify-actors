"""Fail when an actor defines a class, function, method or property that nothing in that actor uses.

Vulture scans each actor directory on its own, because each actor builds as its own
Docker image: a caller with the same name in another actor cannot reach the code.
Tests and conftest.py count as callers, but their own definitions are not reported,
because pytest calls fixtures and hooks by name.
The HTMLParser callbacks (handle_* and unknown_decl) are never reported, because the
parser calls them by name. Ruff already reports unused imports and local variables.
Dataclass fields and module constants are not checked, because asdict() and schema
tests read them.

Usage, from the repository root: python scripts/check_unused_code.py [actor-dir ...]
To keep code that only another library or a lookup calls by name, such as an
http.server do_GET override, add `# noqa: V105` (method), `# noqa: V103`
(function), `# noqa: V102` (class) or `# noqa: V106` (property) to its def line.
"""

import os
import sys
from pathlib import Path

from vulture import Vulture

ROOT = Path(__file__).resolve().parent.parent
REPORTED = {"class", "function", "method", "property"}
# html.parser.HTMLParser calls these by name on its subclasses and their mixins.
IGNORE_NAMES = ["handle_*", "unknown_decl"]
EXCLUDE = ["*/.venv/*", "*/venv/*", "*/storage/*", "*/__pycache__/*"]


def is_test_code(path: Path, actor: Path) -> bool:
    relative = path.relative_to(actor)
    return relative.parts[0] == "tests" or relative.name == "conftest.py"


def check(actor: Path) -> tuple[list[str], bool]:
    vulture = Vulture(ignore_names=IGNORE_NAMES)
    vulture.scavenge([str(actor)], exclude=EXCLUDE)
    unused = [
        f"{os.path.relpath(item.filename)}:{item.first_lineno}: {item.message}"
        for item in vulture.get_unused_code()
        if item.typ in REPORTED and not is_test_code(Path(item.filename).resolve(), actor)
    ]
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

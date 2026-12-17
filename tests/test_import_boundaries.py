"""The line between the developer console and the normal user.

A bug in one must not reach the other. That cannot be a convention people remember - it has to fail a
test, or the next change quietly crosses it again.

The rule:
  app/api/developer/  may not import from the user's side
  app/api/chat/, app/api/voice/, app/api/connectors/, app/api/content/ may not import developer code
  both may use app/capabilities/, app/storage/, app/ai/, app/api/security/

This test reads the source rather than importing it, so a violation is reported with its file and line
instead of an ImportError somewhere at runtime.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = ROOT / "app"

DEVELOPER = APP / "api" / "developer"
USER_SIDE = (
    APP / "user",
    APP / "api" / "chat",
    APP / "api" / "voice",
    APP / "api" / "connectors",
    APP / "api" / "content",
)


def _imported_modules(path: pathlib.Path) -> set[str]:
    """Every module name a file imports, by its dotted path."""
    try:
        tree = ast.parse(path.read_text())
    except (SyntaxError, UnicodeDecodeError):
        return set()

    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def _py_files(folder: pathlib.Path):
    return sorted(p for p in folder.rglob("*.py") if "__pycache__" not in p.parts)


def test_the_developer_console_does_not_reach_into_the_user_side() -> None:
    offenders = []
    for path in _py_files(DEVELOPER):
        for module in _imported_modules(path):
            for folder in USER_SIDE:
                name = "app." + folder.relative_to(APP).as_posix().replace("/", ".")
                if module == name or module.startswith(name + "."):
                    offenders.append(f"{path.relative_to(ROOT)} imports {module}")

    assert not offenders, "developer code importing user code:\n" + "\n".join(offenders)


def test_the_user_side_does_not_reach_into_the_developer_console() -> None:
    offenders = []
    for folder in USER_SIDE:
        if not folder.exists():
            continue
        for path in _py_files(folder):
            for module in _imported_modules(path):
                if module == "app.api.developer" or module.startswith("app.api.developer."):
                    offenders.append(f"{path.relative_to(ROOT)} imports {module}")

    assert not offenders, "user code importing developer code:\n" + "\n".join(offenders)

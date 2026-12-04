#!/usr/bin/env python3
"""Check docstring coverage in the release verifier's production file inventory.

The checker parses source to find missing module overviews, undocumented
functions and methods spanning at least 30 lines, and undocumented definitions
referenced through recognizable imports or module attributes. The Python skill
also calls for documenting consequential side effects and failures. Reviewers
check those contracts and the accuracy of the wording.
"""

from __future__ import annotations

import argparse
import ast
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or not __package__:
    from verify_release import SHIPPED_PYTHON_ROOTS, production_python_files
else:
    from .verify_release import SHIPPED_PYTHON_ROOTS, production_python_files

ROOT = Path(__file__).resolve().parents[1]
LONG_FUNCTION_LINES = 30
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_MODULE_SCOPE_BLOCKS = (ast.If, ast.Try, ast.With)
Reference = tuple[str, str]


@dataclass
class ModuleFacts:
    """Docstring presence and statically resolved references for one production file.

    For each module-level name, ``definitions`` records whether any definition has
    a docstring. ``long_gaps`` gives the line spans of long, undocumented functions.
    ``reached`` identifies names this file references in other production modules.
    """

    path: str
    has_docstring: bool
    definitions: dict[str, bool] = field(default_factory=dict)
    long_gaps: dict[str, int] = field(default_factory=dict)
    reached: set[Reference] = field(default_factory=set)


def module_names(root: Path, files: Sequence[Path]) -> dict[str, dict[str, str]]:
    """For each script root, map every production file to its dotted import name.

    A file's dotted name is its path below the root, the way a script started
    from that root would import it. A package's ``__init__.py`` takes the
    package's own name. The root initializer, when present, has the empty name.
    """
    names: dict[str, dict[str, str]] = {}
    for script_root in SHIPPED_PYTHON_ROOTS:
        base = root / script_root
        known = names.setdefault(script_root.as_posix(), {})
        for path in files:
            if base not in path.parents:
                continue
            parts = list(path.relative_to(base).with_suffix("").parts)
            if parts[-1] == "__init__":
                parts.pop()
            known[path.relative_to(root).as_posix()] = ".".join(parts)
    return names


def _module_scope(statements: Sequence[ast.stmt]) -> Iterator[ast.stmt]:
    """Yield module-level statements, including those guarded by if, try or with."""
    for statement in statements:
        yield statement
        if isinstance(statement, _MODULE_SCOPE_BLOCKS):
            for child in ast.iter_child_nodes(statement):
                if isinstance(child, ast.ExceptHandler):
                    yield from _module_scope(child.body)
            blocks = [getattr(statement, name, []) for name in ("body", "orelse", "finalbody")]
            for block in blocks:
                yield from _module_scope(block)


def _record_definitions(tree: ast.Module, facts: ModuleFacts) -> None:
    for statement in _module_scope(tree.body):
        if isinstance(statement, (*_FUNCTIONS, ast.ClassDef)):
            documented = bool(ast.get_docstring(statement))
            facts.definitions[statement.name] = (
                facts.definitions.get(statement.name, False) or documented
            )

    def visit(node: ast.AST, prefix: str) -> None:
        if isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
            qualified = prefix + node.name
            if isinstance(node, _FUNCTIONS) and not ast.get_docstring(node):
                lines = (node.end_lineno or node.lineno) - node.lineno + 1
                if lines >= LONG_FUNCTION_LINES:
                    facts.long_gaps[qualified] = max(lines, facts.long_gaps.get(qualified, 0))
            prefix = qualified + "."
        for child in ast.iter_child_nodes(node):
            visit(child, prefix)

    visit(tree, "")


def _attribute_chain(node: ast.Attribute) -> list[str] | None:
    names = [node.attr]
    value = node.value
    while isinstance(value, ast.Attribute):
        names.append(value.attr)
        value = value.value
    if not isinstance(value, ast.Name):
        return None
    names.append(value.id)
    names.reverse()
    return names


def _record_references(
    tree: ast.Module, package: str, modules: Mapping[str, str | None], facts: ModuleFacts
) -> None:
    """Collect cross-module references from imports and attribute access.

    Aliases are tracked across the file, including imports inside functions.
    A local variable that reuses a module alias can therefore look like a
    reference to that module.
    """
    aliases: dict[str, set[str]] = {}
    package_parts = package.split(".") if package else []
    # A script root with its own __init__.py adds one importable parent.
    package_depth = len(package_parts) + int("" in modules)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                first = alias.name.partition(".")[0]
                aliases.setdefault(alias.asname or first, set()).add(
                    alias.name if alias.asname else first
                )
        elif isinstance(node, ast.ImportFrom):
            if node.level > package_depth:
                continue
            parts = package_parts[: len(package_parts) + 1 - node.level] if node.level else []
            if node.module:
                parts.append(node.module)
            base = ".".join(parts)
            for alias in node.names:
                local = alias.asname or alias.name
                submodule = f"{base}.{alias.name}" if base else alias.name
                if submodule in modules:
                    aliases.setdefault(local, set()).add(submodule)
                    continue
                target = modules.get(base)
                if target is not None:
                    facts.reached.add((target, alias.name))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        chain = _attribute_chain(node)
        if chain is None:
            continue
        for dotted in aliases.get(chain[0], set()):
            for name in chain[1:]:
                if f"{dotted}.{name}" in modules:
                    dotted = f"{dotted}.{name}"
                    continue
                target = modules.get(dotted)
                if target is not None:
                    facts.reached.add((target, name))
                break


def _visible_modules(
    known: dict[str, str], others: Sequence[dict[str, str]]
) -> dict[str, str | None]:
    """Index importable names, using None for namespace packages that have no file."""
    modules: dict[str, str | None] = {
        name: path for other in reversed(others) for path, name in other.items() if name
    }
    modules.update((name, path) for path, name in known.items())
    for dotted in tuple(modules):
        while "." in dotted:
            dotted = dotted.rpartition(".")[0]
            modules.setdefault(dotted, None)
    return modules


def read_modules(root: Path) -> dict[str, ModuleFacts]:
    """Parse every production module below ``root`` and collect its facts.

    Raises:
        OSError: If a production file cannot be read.
        SyntaxError: If a production file does not parse.
    """
    # For an import shared by a .py file and a package, Python picks the package.
    files = sorted(
        production_python_files(root), key=lambda path: (path.name == "__init__.py", path)
    )
    names = module_names(root, files)
    modules: dict[str, ModuleFacts] = {}
    for script_root, known in names.items():
        others = [other for name, other in names.items() if name != script_root]
        visible = _visible_modules(known, others)
        for key, dotted in known.items():
            path = root / key
            tree = ast.parse(path.read_bytes(), filename=str(path))
            facts = ModuleFacts(key, bool(ast.get_docstring(tree)))
            _record_definitions(tree, facts)
            package = dotted if path.name == "__init__.py" else dotted.rpartition(".")[0]
            _record_references(tree, package, visible, facts)
            modules[key] = facts
    return modules


def shared_definitions(modules: dict[str, ModuleFacts]) -> set[Reference]:
    """Return each module-level definition that a different production module uses.

    A module that imports a name only to pass it on counts as a user of that
    name, so a definition reached through such a module is already included.
    """
    return {
        (target, name)
        for facts in modules.values()
        for target, name in facts.reached
        if target != facts.path and target in modules and name in modules[target].definitions
    }


def documentation_gaps(root: Path) -> dict[str, str]:
    """Find missing docstrings detectable from the production source tree.

    Returns:
        Relative file paths or qualified definitions mapped to the reasons they
        need documentation.

    Raises:
        OSError: A production file could not be read.
        SyntaxError: A production file could not be parsed.
    """
    modules = read_modules(root)
    reasons: dict[str, list[str]] = {}
    for key, facts in modules.items():
        if not facts.has_docstring:
            reasons.setdefault(key, []).append("the module has no overview")
        for qualified, lines in facts.long_gaps.items():
            reasons.setdefault(f"{key}::{qualified}", []).append(f"spans {lines} lines")
    for target, name in shared_definitions(modules):
        if not modules[target].definitions[name]:
            reasons.setdefault(f"{target}::{name}", []).append("used by another module")
    return {key: " and ".join(sorted(reasons[key])) for key in sorted(reasons)}


def main(argv: Sequence[str] | None = None, root: Path = ROOT) -> int:
    """Fail on a missing required docstring. With ``--list``, print the gaps and exit."""
    parser = argparse.ArgumentParser(description="Check required production docstrings.")
    parser.add_argument("--list", action="store_true", help="print every measured gap and exit")
    arguments = parser.parse_args(argv)
    try:
        gaps = documentation_gaps(root)
    except (OSError, ValueError, SyntaxError) as error:
        print(f"Docstring check failed: {error}", file=sys.stderr)
        return 1
    if arguments.list:
        for key, reason in gaps.items():
            print(f"{key}\t{reason}")
        return 0
    if gaps:
        for key, reason in gaps.items():
            print(f"{key}: add a docstring ({reason})", file=sys.stderr)
        print(
            "See .agents/skills/python-development/references/"
            "coding-documentation-api-contracts.md for what a required docstring states.",
            file=sys.stderr,
        )
        return 1
    print("Docstring check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

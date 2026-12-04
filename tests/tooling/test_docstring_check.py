"""Tests for the check that reports missing required docstrings."""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_docstrings as docstrings

REPOSITORY = "scripts"
SETUP = "plugins/tedd/skills/tedd/scripts"
GRAPH = "plugins/tedd/skills/obsidian-knowledge-graph/scripts"
OVERVIEW = '"""Overview."""\n'
SHARED = "used by another module"


def function(name: str, lines: int, *, documented: bool = False, indent: str = "") -> str:
    """Return source for a function that spans exactly ``lines`` lines."""
    body = [f'{indent}    """Explain."""'] if documented else []
    body.extend(f"{indent}    value_{index} = {index}" for index in range(lines - 2 - len(body)))
    return "\n".join([f"{indent}def {name}() -> int:", *body, f"{indent}    return 0", ""])


@contextlib.contextmanager
def repository(files: dict[str, str]) -> Iterator[Path]:
    """Create a disposable checkout that holds only the given files."""
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for relative, source in files.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        yield root


def run_check(root: Path, *arguments: str) -> tuple[int, str, str]:
    """Run the command-line entry point and capture what it prints."""
    output, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        status = docstrings.main(list(arguments), root=root)
    return status, output.getvalue(), errors.getvalue()


class RequiredDocstringTests(unittest.TestCase):
    def test_blank_text_is_a_gap_on_modules_and_definitions(self) -> None:
        source = '"""  """\n' + function("target", 30, documented=True).replace("Explain.", " ")
        path = f"{GRAPH}/core.py"
        with repository(
            {path: source, f"{GRAPH}/entry.py": OVERVIEW + "from core import target\n"}
        ) as root:
            gaps = docstrings.documentation_gaps(root)

        self.assertEqual(
            gaps,
            {path: "the module has no overview", f"{path}::target": f"spans 30 lines and {SHARED}"},
        )

    def test_module_without_an_overview_is_reported_by_its_path(self) -> None:
        files = {
            f"{REPOSITORY}/bare.py": "VALUE = 1\n",
            f"{REPOSITORY}/described.py": OVERVIEW + "VALUE = 1\n",
        }
        with repository(files) as root:
            gaps = docstrings.documentation_gaps(root)

        self.assertEqual(gaps, {f"{REPOSITORY}/bare.py": "the module has no overview"})

    def test_function_needs_a_docstring_from_thirty_lines(self) -> None:
        source = OVERVIEW + function("short", 29) + function("long", 30)
        with repository({f"{REPOSITORY}/sizes.py": source}) as root:
            gaps = docstrings.documentation_gaps(root)

        self.assertEqual(gaps, {f"{REPOSITORY}/sizes.py::long": "spans 30 lines"})

    def test_long_methods_and_nested_functions_use_their_qualified_names(self) -> None:
        source = (
            OVERVIEW
            + "class Reader:\n"
            + function("open", 31, indent="    ")
            + "def outer() -> int:\n"
            + function("inner", 32, indent="    ")
            + "    return inner()\n"
        )
        with repository({f"{GRAPH}/reader.py": source}) as root:
            gaps = docstrings.documentation_gaps(root)

        self.assertEqual(
            gaps,
            {
                f"{GRAPH}/reader.py::Reader.open": "spans 31 lines",
                f"{GRAPH}/reader.py::outer": "spans 34 lines",
                f"{GRAPH}/reader.py::outer.inner": "spans 32 lines",
            },
        )

    def test_documented_definitions_and_small_private_helpers_pass(self) -> None:
        core = (
            OVERVIEW
            + function("shared", 40, documented=True)
            + 'class Shared:\n    """Explain."""\n'
            + function("_helper", 12)
            + function("unused_elsewhere", 12)
        )
        files = {
            f"{GRAPH}/core.py": core,
            f"{GRAPH}/entry.py": OVERVIEW + "from core import Shared, shared\n",
        }
        with repository(files) as root:
            gaps = docstrings.documentation_gaps(root)

        self.assertEqual(gaps, {})


class SharedDefinitionTests(unittest.TestCase):
    CORE = OVERVIEW + "def target() -> int:\n    return 0\n\n\nclass Shape:\n    size = 1\n"

    def test_functions_can_import_different_modules_under_the_same_alias(self) -> None:
        files = {
            f"{GRAPH}/left.py": OVERVIEW + "def first(): pass\n",
            f"{GRAPH}/right.py": OVERVIEW + "def second(): pass\n",
            f"{GRAPH}/entry.py": OVERVIEW
            + "def one():\n    import left as impl\n    return impl.first()\n"
            + "def two():\n    import right as impl\n    return impl.second()\n",
        }
        with repository(files) as root:
            self.assertEqual(
                docstrings.documentation_gaps(root),
                {f"{GRAPH}/left.py::first": SHARED, f"{GRAPH}/right.py::second": SHARED},
            )

    def gaps_for(self, importer_path: str, importer: str) -> dict[str, str]:
        files = {
            f"{GRAPH}/package/__init__.py": OVERVIEW,
            f"{GRAPH}/package/core.py": self.CORE,
            importer_path: OVERVIEW + importer,
        }
        with repository(files) as root:
            return docstrings.documentation_gaps(root)

    def test_each_way_of_reaching_a_definition_from_another_module_counts(self) -> None:
        target = f"{GRAPH}/package/core.py::target"
        cases = {
            "absolute import": (f"{GRAPH}/entry.py", "from package.core import target\n"),
            "renamed import": (f"{GRAPH}/entry.py", "from package.core import target as run\n"),
            "relative import": (f"{GRAPH}/package/near.py", "from .core import target\n"),
            "parent relative import": (
                f"{GRAPH}/package/inner/deep.py",
                "from ..core import target\n",
            ),
            "module attribute": (
                f"{GRAPH}/package/near.py",
                "from . import core\nRESULT = core.target()\n",
            ),
            "dotted module attribute": (
                f"{GRAPH}/entry.py",
                "import package.core\nRESULT = package.core.target()\n",
            ),
            "module alias attribute": (
                f"{GRAPH}/entry.py",
                "import package.core as core\nRESULT = core.target()\n",
            ),
            "renamed module attribute": (
                f"{GRAPH}/entry.py",
                "from package import core as renamed\nRESULT = renamed.target()\n",
            ),
            "another script root": (f"{SETUP}/setup.py", "from package.core import target\n"),
            "package initializer": (
                f"{GRAPH}/package/__init__.py",
                "from .core import target\n",
            ),
            "script root initializer": (
                f"{GRAPH}/__init__.py",
                "from package.core import target\n",
            ),
            "relative import from script root initializer": (
                f"{GRAPH}/__init__.py",
                "from .package.core import target\n",
            ),
            "import inside a function": (
                f"{REPOSITORY}/tool.py",
                "def run() -> int:\n    from package.core import target\n    return target()\n",
            ),
        }
        for name, (path, importer) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.gaps_for(path, importer), {target: SHARED})

    def test_nested_namespace_package_exposes_its_module(self) -> None:
        core = f"{GRAPH}/outer/inner/core.py"
        for importer in (
            "import outer.inner.core\nRESULT = outer.inner.core.target()\n",
            "from outer import inner\nfrom outer.inner import core\nRESULT = inner.core.target()\n",
        ):
            files = {
                core: self.CORE,
                f"{GRAPH}/outer/__init__.py": OVERVIEW,
                f"{GRAPH}/entry.py": OVERVIEW + importer,
            }
            with self.subTest(importer=importer), repository(files) as root:
                self.assertEqual(docstrings.documentation_gaps(root), {f"{core}::target": SHARED})

    def test_relative_import_cannot_reach_above_its_script_root(self) -> None:
        for path, statement in (
            ("entry.py", "from .core import target"),
            ("package/entry.py", "from ..core import target"),
        ):
            files = {
                f"{GRAPH}/core.py": self.CORE,
                f"{GRAPH}/package/__init__.py": OVERVIEW,
                f"{GRAPH}/{path}": OVERVIEW + statement + "\n",
            }
            with self.subTest(path=path), repository(files) as root:
                self.assertEqual(docstrings.documentation_gaps(root), {})

    def test_class_used_by_another_module_needs_a_docstring(self) -> None:
        gaps = self.gaps_for(f"{GRAPH}/entry.py", "from package.core import Shape\n")

        self.assertEqual(gaps, {f"{GRAPH}/package/core.py::Shape": SHARED})

    def test_shadowed_file_still_needs_an_overview_and_imports_reach_the_package(self) -> None:
        files = {
            f"{GRAPH}/core.py": "VALUE = 1\n",
            f"{GRAPH}/core/__init__.py": self.CORE,
            f"{GRAPH}/entry.py": OVERVIEW + "from core import target\n",
        }
        with repository(files) as root:
            self.assertEqual(
                docstrings.documentation_gaps(root),
                {
                    f"{GRAPH}/core.py": "the module has no overview",
                    f"{GRAPH}/core/__init__.py::target": SHARED,
                },
            )

    def test_attribute_of_a_shared_definition_is_not_read_as_a_module_member(self) -> None:
        importer = "from package import core\nVALUE = core.Shape.target\n"

        gaps = self.gaps_for(f"{GRAPH}/entry.py", importer)

        self.assertEqual(gaps, {f"{GRAPH}/package/core.py::Shape": SHARED})

    def test_definition_reached_through_a_module_that_passes_it_on_is_shared(self) -> None:
        files = {
            f"{GRAPH}/package/__init__.py": OVERVIEW + "from .core import target\n",
            f"{GRAPH}/package/core.py": self.CORE,
            f"{GRAPH}/facade.py": OVERVIEW + "from package import target\n",
            f"{GRAPH}/entry.py": OVERVIEW + "import facade\nRESULT = facade.target()\n",
        }
        with repository(files) as root:
            gaps = docstrings.documentation_gaps(root)

        self.assertEqual(gaps, {f"{GRAPH}/package/core.py::target": SHARED})

    def test_use_that_does_not_cross_production_modules_is_not_shared(self) -> None:
        core = f"{GRAPH}/package/core.py"
        entry = f"{GRAPH}/entry.py"
        cases = {
            "same module": (core, self.CORE + "RESULT = target()\n"),
            "module importing itself": (
                core,
                self.CORE + "from package import core\nRESULT = core.target()\n",
            ),
            "test module": (f"{GRAPH}/test_core.py", "from package.core import target\n"),
            "tests folder": (f"{GRAPH}/tests/check.py", "from package.core import target\n"),
            "other name": (
                entry,
                OVERVIEW + "from package import core\nVALUE = core.missing\n",
            ),
            "unrelated module": (entry, OVERVIEW + "import json\nVALUE = json.target\n"),
        }
        for name, (path, source) in cases.items():
            with self.subTest(name):
                files = {
                    f"{GRAPH}/package/__init__.py": OVERVIEW,
                    core: self.CORE,
                    path: source,
                }
                with repository(files) as root:
                    self.assertEqual(docstrings.documentation_gaps(root), {})

    def test_definition_guarded_at_module_level_is_still_shared(self) -> None:
        core = (
            OVERVIEW
            + "import sys\n\n"
            + "if sys.platform == 'win32':\n"
            + "    def target() -> int:\n        return 1\n"
            + "else:\n"
            + "    def target() -> int:\n        return 2\n\n"
            + "try:\n    import fcntl\n"
            + "except ImportError:\n"
            + "    def lock() -> None:\n        return None\n"
        )
        files = {
            f"{GRAPH}/core.py": core,
            f"{GRAPH}/entry.py": OVERVIEW + "from core import lock, target\n",
        }
        with repository(files) as root:
            gaps = docstrings.documentation_gaps(root)

        self.assertEqual(
            gaps, {f"{GRAPH}/core.py::lock": SHARED, f"{GRAPH}/core.py::target": SHARED}
        )

    def test_one_documented_variant_covers_a_conditionally_defined_name(self) -> None:
        for documented_branch in ("if", "else"):
            with self.subTest(documented_branch=documented_branch):
                first = '        """Explain."""\n' if documented_branch == "if" else ""
                second = '        """Explain."""\n' if documented_branch == "else" else ""
                core = (
                    OVERVIEW
                    + "import sys\n\n"
                    + "if sys.platform == 'win32':\n"
                    + f"    def target() -> int:\n{first}        return 1\n"
                    + "else:\n"
                    + f"    def target() -> int:\n{second}        return 2\n"
                )
                files = {
                    f"{GRAPH}/core.py": core,
                    f"{GRAPH}/entry.py": OVERVIEW + "from core import target\n",
                }
                with repository(files) as root:
                    self.assertEqual(docstrings.documentation_gaps(root), {})

    def test_long_shared_definition_reports_both_reasons(self) -> None:
        files = {
            f"{GRAPH}/core.py": OVERVIEW + function("target", 30),
            f"{GRAPH}/entry.py": OVERVIEW + "from core import target\n",
        }
        with repository(files) as root:
            gaps = docstrings.documentation_gaps(root)

        self.assertEqual(gaps, {f"{GRAPH}/core.py::target": f"spans 30 lines and {SHARED}"})


class DocstringCommandTests(unittest.TestCase):
    GAP = f"{REPOSITORY}/sizes.py::long"
    FILES = {f"{REPOSITORY}/sizes.py": OVERVIEW + function("long", 30)}

    def test_checker_loads_as_a_repository_module(self) -> None:
        result = subprocess.run(
            [sys.executable, "-E", "-B", "-m", "scripts.check_docstrings", "--help"],
            cwd=docstrings.ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--list", result.stdout)

    def test_gap_fails_and_names_the_definition(self) -> None:
        with repository(self.FILES) as root:
            status, output, errors = run_check(root)

        self.assertEqual(status, 1)
        self.assertEqual(output, "")
        self.assertIn(self.GAP, errors)
        self.assertIn("spans 30 lines", errors)

    def test_documented_source_passes(self) -> None:
        resolved = {f"{REPOSITORY}/sizes.py": OVERVIEW + function("long", 30, documented=True)}
        with repository(resolved) as root:
            status, _output, errors = run_check(root)

        self.assertEqual((status, errors), (0, ""))

    def test_source_that_does_not_parse_fails_the_check(self) -> None:
        with repository({f"{REPOSITORY}/broken.py": "def broken(:\n"}) as root:
            status, _output, errors = run_check(root)

        self.assertEqual(status, 1)
        self.assertIn("Docstring check failed", errors)

    def test_list_prints_every_gap_with_its_reason(self) -> None:
        with repository(self.FILES) as root:
            status, output, errors = run_check(root, "--list")

        self.assertEqual((status, errors), (0, ""))
        self.assertEqual(output, f"{self.GAP}\tspans 30 lines\n")

    def test_repository_has_no_docstring_debt(self) -> None:
        gaps = docstrings.documentation_gaps(docstrings.ROOT)
        self.assertEqual(gaps, {})


if __name__ == "__main__":
    unittest.main()

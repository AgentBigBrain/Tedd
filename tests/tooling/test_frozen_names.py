"""Contracts that must survive the graph module renames."""

import ast
import unittest
from pathlib import Path

# Independent inventory from RC17, including the v3 migration and rollback controls.
FROZEN = frozenset(
    {
        ".knowledge_graph_v4",
        ".rollback-v3.json",
        "].legacy_surface_derived",
        "graph-v3-wm",
        "graph-v4-baseline-wm",
        "graph-v4-migration-",
        "handle_v4_command",
        "import_v3_graph",
        "init-v4",
        "initialize_v4",
        "json_v3",
        "knowledge-graph-v4-migration-manifest",
        "knowledge-graph-v4-sqlite-backup",
        "knowledge_graph_v4",
        "legacy",
        "legacyBIOS",
        "legacy_derived",
        "legacy_entity_id",
        "legacy_header_json",
        "legacy_import",
        "legacy_name",
        "legacy_payload_semantics",
        "legacy_revision_history_available",
        "legacy_v3_backup_path",
        "legacy_watermark",
        "project_v4",
        "recoverable_v3_backup",
        "redact_v4",
        "register_v4_subcommands",
        "resolve_loop_v4",
        "should_handle_v4",
        "source-v3",
        "sqlite_v4",
        "sqlite_v4_wal",
        "upgrade-v4",
        "upgrade_v3_to_v4",
        "user-v2",
        "user-v2_ep.sock",
        "user-v2_fd.sock",
        "user-v2_qemu.sock",
        "v2",
        "v2-to-v3.identity-surfaces-journal.1",
        "v3",
        "v3-json",
        "v3-json-sha256",
        "v3-to-v4.sqlite-wal.1",
        "v3-to-v4.sqlite-wal.3",
        "v3_legacy_watermark",
        "v3_source_sha256",
        "v4",
        "v4-canonical-json-sha256",
        "v4-sqlite-wal",
        "v4_baseline_watermark",
        "v4_capture_dependencies",
        "v4_migration_manifest",
        "v4_redirect",
    }
)


class FrozenNamesTests(unittest.TestCase):
    def test_compatibility_literals_remain_in_shipped_code(self) -> None:
        root = Path(__file__).resolve().parents[2] / "plugins/tedd"
        found = set()
        for path in root.rglob("*.py"):
            tree = ast.parse(path.read_bytes(), filename=str(path))
            for node in ast.walk(tree):
                if (
                    isinstance(
                        node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
                    )
                    and ast.get_docstring(node, clean=False) is not None
                ):
                    node.body.pop(0)
            found.update(
                n.value
                for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            )
        self.assertEqual(len(FROZEN), 56)
        self.assertFalse(FROZEN - found, sorted(FROZEN - found))

"""Exercise independent released and current readers against the same synthetic state."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = Path("plugins/tedd/skills/obsidian-knowledge-graph/scripts")
RELEASES = {
    "v1.2.0-rc.17": "bb315cb93fe519634ddbd4905ac58e89e75582d1",
    "v1.2.0-rc.18": "b86806fd3acc66086a4946d6ee7b000fa9490137",
}


def release_scripts(tag: str, commit: str, dest: Path) -> Path:
    ref = f"refs/tags/{tag}^{{commit}}"
    # A Windows environment reset can drop empty GIT_CONFIG_VALUE_* entries
    # from the native environment while os.environ still contains them.
    env = os.environ.copy()
    actual = subprocess.run(
        ["git", "rev-parse", "--verify", ref], cwd=ROOT, env=env, text=True, capture_output=True
    )
    if actual.returncode or actual.stdout.strip() != commit:
        raise AssertionError(f"Expected {tag} at {commit}. Fetch the release tags before testing.")
    data = subprocess.check_output(
        ["git", "archive", "--format=zip", commit, SCRIPTS.as_posix()], cwd=ROOT, env=env
    )
    with zipfile.ZipFile(io.BytesIO(data)) as files:
        files.extractall(dest)
    return dest / SCRIPTS


def exercise(scripts: Path, root: Path, step: str) -> dict[str, object]:
    # Each process imports exactly one checkout, including its storage dependencies.
    sys.path.insert(0, str(scripts))
    import knowledge_graph as graph
    import knowledge_graph_v4 as v4
    from platform_support import set_private_path_mode

    assert Path(graph.__file__).resolve().parent == scripts.resolve()
    config = root / "config.json"
    db = root / "graph.sqlite3"

    def cli(*args: str) -> dict:
        stream = io.StringIO()
        with (
            redirect_stdout(stream),
            patch.object(sys, "argv", ["graph", "--config", str(config), *args]),
        ):
            code = graph.main()
        if code:
            raise AssertionError((step, args[0], stream.getvalue()[:300]))
        return json.loads(stream.getvalue())

    def private(path: Path) -> None:
        path.mkdir(exist_ok=True, mode=0o700)
        set_private_path_mode(path, 0o700)

    private(root)
    if step in ("create", "restore"):
        private(root / "vault")
        cli("configure", "--store", str(db), "--vault", str(root / "vault"))
    assert Path(json.loads(config.read_text("utf-8"))["store_path"]) == db
    if step == "create":
        cli("init-v4")
        with v4.open_store(db) as store:
            store.register_consumer("reader", agent_id="agent", task_id="task")
        packet = {
            "source": {
                "kind": "log",
                "role": "tool",
                "title": "Sample restore check",
                "observed_at": "2026-11-01T09:00:00Z",
                "source_tier": "validated_structured_candidate",
            },
            "entities": [
                {"id": "entity_demo", "ref": "sample", "type": "project", "name": "Sample project"},
                {"id": "entity_other", "ref": "other", "type": "project", "name": "Unrelated"},
            ],
            "observations": [
                {
                    "family": "verification",
                    "key": "backup_restore",
                    "value": "Sample backup opened on Stra\u00dfe",
                    "entity_refs": ["sample"],
                },
                {
                    "family": "verification",
                    "key": "other",
                    "value": "Other marker",
                    "entity_refs": ["other"],
                },
            ],
            "open_loops": [
                {
                    "id": "loop_demo",
                    "title": "Check restore",
                    "summary": "Verify sample",
                    "created_at": "2026-11-01T09:00:00Z",
                    "status": "open",
                    "entity_refs": ["sample"],
                }
            ],
            "decisions": [
                {
                    "id": "decision_private",
                    "title": "Private",
                    "summary": "Erase this example",
                    "decided_at": "2026-11-01T09:00:00Z",
                    "status": "accepted",
                    "entity_refs": ["sample"],
                }
            ],
        }
        data = root / "sample.json"
        graph.atomic_write(data, json.dumps(packet))

        def provenance() -> list[str]:
            return [
                "--producer-agent-id",
                "agent",
                "--task-id",
                "task",
                "--producer-run-id",
                "run",
                "--discovery-kind",
                "verification",
                "--based-on-watermark",
                str(cli("doctor")["graph"]["watermark"]),
            ]

        args = [
            "capture",
            "--input",
            str(data),
            "--consumer-id",
            "reader",
            "--authority-ceiling",
            "validated_structured_candidate",
            *provenance(),
        ]
        plan = str(root / "plan.json")
        preview = cli(*args, "--dry-run", "--plan-output", plan)
        approved = [
            *args,
            "--expect-plan-file",
            plan,
            "--expect-fingerprint",
            preview["fingerprint"],
        ]
        assert cli(*approved)["status"] == "captured"
        before = cli("doctor")["graph"]["watermark"]
        assert cli(*approved)["status"] == "duplicate"
        assert cli("doctor")["graph"]["watermark"] == before
        cli("resolve-loop", "--id", "loop_demo", "--resolution", "Verified", *provenance())
        cli("redact", "--id", "decision_private", *provenance())
        cli(
            "subscribe",
            "--consumer-id",
            "reader",
            "--subscription-id",
            "scope_demo",
            "--subject-id",
            "entity_demo",
        )
    if step == "candidate":
        cli("backup", "--output", str(root / "backup.db"))
    if step == "write":
        previous = cli("doctor")["graph"]["watermark"]
        amendment = json.loads((root / "sample.json").read_bytes())
        amendment["source"]["title"] = "Current writer"
        amendment["observations"] = [{**amendment["observations"][0], "value": "Updated backup"}]
        for collection in ("decisions", "open_loops"):
            del amendment[collection]
        data = root / "update.json"
        graph.atomic_write(data, json.dumps(amendment))
        review = str(root / "update-plan.json")
        write = [
            "capture",
            "--input",
            str(data),
            "--consumer-id",
            "reader",
            "--producer-agent-id",
            "agent",
            "--task-id",
            "task",
            "--producer-run-id",
            "update",
            "--discovery-kind",
            "verification",
            "--based-on-watermark",
            str(previous),
        ]
        preview = cli(*write, "--dry-run", "--plan-output", review)
        assert (
            cli(
                *write, "--expect-plan-file", review, "--expect-fingerprint", preview["fingerprint"]
            )["status"]
            == "captured"
        )
        cli("reindex")
    check = cli("validate", "--full")
    assert check["valid"], check["errors"]
    state = check["state"]
    assert cli("doctor")["graph"]["watermark"] == state["watermark"]
    record = cli("get", "--id", "loop_demo")
    assert record["payload"]["status"] == "resolved"
    ranked = cli("recall", "backup")
    context = cli("context", "--subscription-id", "scope_demo")
    assert "Erase this example" not in json.dumps(context)
    with v4.open_store(db, readonly=True) as store:
        search = store.search_subscription("scope_demo", "backup")
        assert search["result_count"] >= 1
        assert not store.search_subscription("scope_demo", "entity_other")["result_count"]
        if step in ("candidate", "restore"):
            assert store.search_subscription("scope_demo", "STRASSE")["result_count"] >= 1
    cli("project", "--mode", "review_safe")
    vault = root / "vault"
    manifest = json.loads(next(vault.rglob(".codex-projection-manifest.json")).read_bytes())
    return {
        "state": [state[k] for k in ("store_id", "generation", "watermark", "journal_head_hash")],
        "exact": record,
        "ranked": ranked,
        "context": context["records"],
        "search": search,
        "notes": manifest["content_hashes"],
    }


class CrossReleaseTests(unittest.TestCase):
    def run_stage(self, scripts: Path, root: Path, step: str) -> dict:
        result = subprocess.run(
            [sys.executable, "-I", "-B", __file__, str(scripts), str(root), step],
            cwd=root.parent,
            timeout=60,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace")[-1400:])
        return json.loads(result.stdout)

    def test_release_identity_is_required_before_import(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            with self.assertRaisesRegex(AssertionError, "Expected v1.2.0-rc.17"):
                release_scripts("v1.2.0-rc.17", RELEASES["v1.2.0-rc.18"], Path(name))

    def test_released_graphs_round_trip_through_current_readers(self) -> None:
        from platform_support import set_private_path_mode

        for tag, commit in RELEASES.items():
            with self.subTest(tag=tag), tempfile.TemporaryDirectory() as name:
                tmp = Path(name).resolve()
                set_private_path_mode(tmp, 0o700)
                old = release_scripts(tag, commit, tmp)
                graph = tmp / "original"
                original = self.run_stage(old, graph, "create")
                current = ROOT / SCRIPTS
                self.assertEqual(self.run_stage(current, graph, "candidate"), original)
                copy = graph / "backup.db"
                manifest = json.loads((graph / "backup.db.manifest.json").read_bytes())
                self.assertEqual(manifest["format"], "knowledge-graph-v4-sqlite-backup")
                self.assertEqual(hashlib.sha256(copy.read_bytes()).hexdigest(), manifest["sha256"])
                self.assertEqual(
                    [
                        manifest[key]
                        for key in ("store_id", "generation", "watermark", "journal_head_hash")
                    ],
                    original["state"],
                )
                restored = tmp / "restored"
                restored.mkdir(mode=0o700)
                set_private_path_mode(restored, 0o700)
                target = restored / "graph.sqlite3"
                shutil.copyfile(copy, target)
                set_private_path_mode(target, 0o600)
                recovered = self.run_stage(current, restored, "restore")
                # The independent vault has a different ownership key and signatures.
                self.assertEqual(recovered.pop("notes").keys(), original["notes"].keys())
                self.assertEqual(recovered, {k: v for k, v in original.items() if k != "notes"})
                with target.open("r+b") as database:
                    database.write(b"bad header")
                with self.assertRaises(AssertionError):
                    self.run_stage(current, restored, "check")
                changed = self.run_stage(current, graph, "write")
                self.assertEqual(changed["state"][2], original["state"][2] + 1)
                self.assertEqual(self.run_stage(old, graph, "check"), changed)


if __name__ == "__main__":
    print(json.dumps(exercise(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])))

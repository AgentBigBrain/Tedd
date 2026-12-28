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
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = Path("plugins/tedd/skills/obsidian-knowledge-graph/scripts")
RELEASES = {
    "v1.2.0-rc.17": "bb315cb93fe519634ddbd4905ac58e89e75582d1",
    "v1.2.0-rc.18": "b86806fd3acc66086a4946d6ee7b000fa9490137",
}
RC19 = ("v1.2.0-rc.19", "40d3c4212ce36f968d9018cc19b2787bb4c3e765")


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
    dated = step.startswith("dated-")
    if dated:
        step = step.removeprefix("dated-")
        at = "2099-01-01T00:00:00Z" if step == "after" else "2098-12-31T23:59:59Z"
        v4.utc_now = lambda: at
        graph.utc_now = lambda: "2099-01-01T00:00:00Z" if step == "expired" else at
    config = root / "config.json"
    db = root / "graph.sqlite3"

    def cli(*args: str, refused: bool = False) -> dict:
        stream = io.StringIO()
        errors = io.StringIO()
        with (
            redirect_stdout(stream),
            redirect_stderr(errors),
            patch.object(sys, "argv", ["graph", "--config", str(config), *args]),
        ):
            code = graph.main()
        if refused:
            assert code and not stream.getvalue()
            return json.loads(errors.getvalue())
        if code:
            raise AssertionError((step, args[0], (errors.getvalue() or stream.getvalue())[:300]))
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
        if dated:
            city = {
                "family": "personal",
                "key": "city",
                "subject_refs": ["entity_demo"],
                "surface_id": "surface_city",
                "value": "Austin",
                "valid_from": "2026-11-01T00:00:00Z",
            }
            packet["claims"] = [city]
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
        if dated:
            change = root / "dated.json"
            graph.atomic_write(
                change,
                json.dumps(
                    {
                        "source": {
                            **packet["source"],
                            "observed_at": "2026-11-02T09:00:00Z",
                            "title": "Address supplied in advance",
                        },
                        "claims": [
                            {
                                **city,
                                "value": "Denver",
                                "valid_from": "2099-01-01T00:00:00Z",
                                "conflict_policy": "replace",
                            }
                        ],
                    }
                ),
            )
            replacement = [
                "capture",
                "--input",
                str(change),
                "--consumer-id",
                "reader",
                "--authority-ceiling",
                "validated_structured_candidate",
                "--allow-replace",
                *provenance(),
            ]
            path = str(root / "dated.plan")
            change_plan = cli(*replacement, "--dry-run", "--plan-output", path)
            assert (
                cli(
                    *replacement,
                    "--expect-plan-file",
                    path,
                    "--expect-fingerprint",
                    change_plan["fingerprint"],
                )["status"]
                == "captured"
            )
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
    if step == "expired":
        result = cli("project", "--mode", "review_safe", refused=True)
        assert "date boundary" in result["error"]
    else:
        cli("project", "--mode", "review_safe")
    vault = root / "vault"
    manifest_path = next(vault.rglob(".codex-projection-manifest.json"))
    manifest = json.loads(manifest_path.read_bytes())
    if dated:
        return dated_snapshot(graph, config, manifest_path.parent, manifest, context, state)
    pages = verified_pages(graph, config, manifest_path.parent, manifest)
    return {
        "state": [state[k] for k in ("store_id", "generation", "watermark", "journal_head_hash")],
        "exact": record,
        "ranked": ranked,
        "context": context["records"],
        "search": search,
        "notes": manifest["content_hashes"],
        "layout": owner_pages(pages),
    }


def verified_pages(graph, config, path, manifest) -> dict[str, bytes]:
    key = json.loads(config.read_bytes())["projection_manifest_key"]
    return dict(signed_files(graph, path, manifest, key))


def owner_pages(pages: dict[str, bytes]) -> dict[str, str]:
    """Only the dashboard and the two project pages have new layouts in this fixture."""
    layout = {"00 Dashboard.md": pages["00 Dashboard.md"].decode()}
    for key in ("entity_demo", "entity_other"):
        name, text = next(
            (n, data.decode())
            for n, data in pages.items()
            if n.startswith("10 Entities/") and f'kg_id: "{key}"'.encode() in data
        )
        layout[name] = text
    return layout


def signed_files(graph, path, manifest, key):
    """Verify manifest ownership and every file before interpreting the Markdown."""
    hashes = manifest["content_hashes"]
    assert manifest["signature"] == graph.projection_manifest_signature(
        key,
        manifest["root_id"],
        manifest["mode"],
        manifest["generated_files"],
        schema_version=manifest["schema_version"],
        graph_watermark=manifest["graph_watermark"],
        graph_sha256=manifest["graph_sha256"],
        content_hashes=hashes,
        canonical_store_schema_version=manifest["canonical_store_schema_version"],
        projection_payload_schema_version=manifest["projection_payload_schema_version"],
    )
    assert set(hashes) == set(manifest["generated_files"])
    for name, digest in hashes.items():
        data = (path / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest
        assert graph.projection_file_marker(key, manifest["root_id"], name).encode() in data
        yield name, data


def dated_snapshot(graph, config, path, manifest, context, state):
    """Expose only the intentional layout differences after verification."""
    hashes = manifest["content_hashes"]
    affected = {"00 Dashboard.md", "30 Bases/claims.base"}
    claims = {}
    pages = verified_pages(graph, config, path, manifest)
    layout = owner_pages(pages)
    affected.update(layout)
    for name, data in pages.items():
        if name.startswith("10 Entities/") and b'kg_id: "entity_demo"' in data:
            affected.add(name)
            entity = data.decode()
        if name.startswith("11 Claims/"):
            affected.add(name)
            claims[name] = data.decode()
    assert len(claims) == 2 and len(affected) == 6
    for claim in claims.values():
        if "Austin" in claim:
            # The redacted decision shares this statement's evidence.
            assert "Evidence used: Evidence is not available in this view" in claim
            assert "Sample restore check" not in claim
            continue
        target = claim.split("Evidence used: [[", 1)[1].split("|", 1)[0]
        assert target.startswith(f"{path.name}/20 Evidence/")
        note = target.removeprefix(f"{path.name}/") + ".md"
        assert note in hashes
        assert "Address supplied in advance" in (path / note).read_text(encoding="utf-8")
    return {
        "hashes": hashes,
        "adjusted": sorted(affected),
        "claims": claims,
        "entity": entity,
        "layout": layout,
        "dashboard": (path / "00 Dashboard.md").read_text(encoding="utf-8"),
        "table": (path / "30 Bases/claims.base").read_text(encoding="utf-8"),
        "digest": manifest["graph_sha256"],
        "state": state,
        "facts": context["current_state"]["items"],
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

    def test_dated_address_round_trip_keeps_unrelated_hashes_and_supporting_links(self) -> None:
        from platform_support import set_private_path_mode

        with tempfile.TemporaryDirectory() as name:
            tmp = Path(name).resolve()
            set_private_path_mode(tmp, 0o700)
            old = release_scripts(*RC19, tmp)
            root = tmp / "dated"
            original = self.run_stage(old, root, "dated-create")
            self.assertEqual(original["facts"][0]["value"], "Denver")
            before = self.run_stage(ROOT / SCRIPTS, root, "dated-before")
            self.assertEqual(before["facts"][0]["value"], "Austin")
            self.assertIn("Austin", before["entity"].split("### Current")[1].split("###")[0])
            self.assertIn("Denver", before["entity"].split("### Upcoming")[1].split("###")[0])
            self.assertIn("2099-01-01", before["dashboard"])
            self.assertIn("claim_period", before["table"])
            for key in ("entity", "dashboard", "table"):
                self.assertNotIn("partial view", before[key])
            self.assertEqual(before, self.run_stage(ROOT / SCRIPTS, root, "dated-before"))
            after = self.run_stage(ROOT / SCRIPTS, root, "dated-after")
            held = self.run_stage(ROOT / SCRIPTS, root, "dated-expired")
            self.assertEqual(held["hashes"], after["hashes"])
            self.assertEqual(held["digest"], after["digest"])
            self.assertEqual(after["facts"][0]["value"], "Denver")
            self.assertIn("Denver", after["entity"].split("### Current")[1].split("###")[0])
            self.assertIn("Austin", after["entity"].split("### Historical")[1])
            self.assertNotEqual(before["digest"], after["digest"])
            for reading in (before, after):
                self.assertEqual(original["state"], reading["state"])
                self.assertEqual(original["hashes"].keys(), reading["hashes"].keys())
                self.assertEqual(reading["adjusted"], original["adjusted"])
                changed = {k for k, v in original["hashes"].items() if reading["hashes"][k] != v}
                self.assertEqual(changed, set(original["adjusted"]))
                self.assertIn("## Graph views", reading["dashboard"])
                self.assertIn("## Timeline", reading["entity"])
                overview = reading["entity"].split("## At a glance")[1].split("\n## ")[0]
                self.assertIn("**Now** · City · [[", overview)
                for city in ("Austin", "Denver"):
                    self.assertIn(f"|{city}]] — {city}; from ", reading["entity"])
                self.assertIn("Austin" if reading is before else "Denver", overview)
                self.assertNotIn("Denver" if reading is before else "Austin", overview)
                for name, text in reading["layout"].items():
                    if 'kg_id: "entity_other"' in text:
                        self.check_insertions(name, original["layout"][name], text)
                for path, claim in reading["claims"].items():
                    self.assertIn(path.removesuffix(".md"), reading["entity"])
                    original_city = "Austin" in claim
                    lifecycle = "superseded" if original_city else "current"
                    self.assertIn(f'lifecycle: "{lifecycle}"', claim)
                    period = "historical" if original_city else "upcoming"
                    if original_city == (reading is before):
                        period = "effective"
                    self.assertIn(f'claim_period: "{period}"', claim)
            self.assertEqual(before, self.run_stage(ROOT / SCRIPTS, root, "dated-before"))
            self.assertEqual(original, self.run_stage(old, root, "dated-check"))

    def check_insertions(self, name: str, original: str, text: str) -> None:
        """Removing just the new sections must recover the exact earlier signed page."""
        self.assertNotIn("Erase this example", text)
        if name == "00 Dashboard.md":
            self.assertIn("30 Bases/events.base", text)
            sections = [("Graph views", "How to read this view")]
        else:
            self.assertIn("Observations/", text)
            self.assertIn("## Timeline", text)
            first = "Details by topic" if "## Details by topic" in text else "Timeline"
            sections = [("At a glance", "What Tedd remembers"), (first, "Relationships")]
        for start, end in sections:
            begin = "\n## " + start + "\n"
            self.assertEqual(text.count(begin), 1)
            text = text[: text.index(begin)] + text[text.index("\n## " + end + "\n") :]
        self.assertEqual(text, original)

    def compare_layout(self, earlier: dict, candidate: dict) -> None:
        unchanged = set(earlier) - {"notes", "layout"}
        self.assertEqual(earlier.keys(), candidate.keys())
        for field in unchanged:
            self.assertEqual(earlier[field], candidate[field], field)
        self.assertEqual(earlier["notes"].keys(), candidate["notes"].keys())
        self.assertEqual(earlier["layout"].keys(), candidate["layout"].keys())
        changed = {k for k, v in earlier["notes"].items() if candidate["notes"][k] != v}
        self.assertEqual(changed, set(earlier["layout"]))
        for name, text in candidate["layout"].items():
            self.check_insertions(name, earlier["layout"][name], text)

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
                personal = graph / "vault" / "Untouched.md"
                personal.write_text("Keep", encoding="utf-8")
                candidate = self.run_stage(current, graph, "candidate")
                self.compare_layout(original, candidate)
                unrelated = {**candidate["notes"], "30 Bases/events.base": "changed"}
                with self.assertRaises(AssertionError):
                    self.compare_layout(original, {**candidate, "notes": unrelated})
                self.assertEqual(self.run_stage(current, graph, "check"), candidate)
                self.assertEqual(self.run_stage(old, graph, "check"), original)
                self.assertEqual(personal.read_text("utf-8"), "Keep")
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
                restored_layout = recovered.pop("layout")
                for path, text in candidate["layout"].items():
                    self.assertEqual(
                        restored_layout[path].split("<!-- codex-generated:")[0],
                        text.split("<!-- codex-generated:")[0],
                    )
                self.assertEqual(
                    recovered, {k: v for k, v in original.items() if k not in ("notes", "layout")}
                )
                with target.open("r+b") as database:
                    database.write(b"bad header")
                with self.assertRaises(AssertionError):
                    self.run_stage(current, restored, "check")
                changed = self.run_stage(current, graph, "write")
                self.assertEqual(changed["state"][2], original["state"][2] + 1)
                self.compare_layout(self.run_stage(old, graph, "check"), changed)
                self.assertEqual(personal.read_text("utf-8"), "Keep")


if __name__ == "__main__":
    print(json.dumps(exercise(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])))

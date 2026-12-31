#!/usr/bin/env python3
"""Compatibility contracts for the extracted v4 schema and query kernels."""

from __future__ import annotations

import hashlib
import inspect
import os
import tempfile
import unittest
from collections.abc import Callable, Iterable
from functools import partial
from pathlib import Path
from typing import cast
from unittest import mock

import knowledge_graph as v3  # noqa: E402
import knowledge_graph_v4 as v4  # noqa: E402
import knowledge_graph_v4_cli as v4_cli  # noqa: E402
from platform_support import set_private_path_mode  # noqa: E402
from tedd_knowledge_graph import v4_queries, v4_schema, v4_search_terms  # noqa: E402

from tests.support.graph_cases import (  # noqa: E402
    PLAN_KEY as FIXTURE_PLAN_KEY,
)
from tests.support.graph_cases import (  # noqa: E402
    V4TestCase,
    applied,
    canonical_v3_bytes,
    change,
    current_claim_key,
    scheduled_commit,  # noqa: E402
    surface_key,
)

PLAN_KEY = bytes.fromhex("77" * 32)

EXPECTED_PUBLIC_EXPORTS = [
    "SCHEMA_VERSION",
    "SCHEMA_USER_VERSION",
    "COLLECTIONS",
    "RecordChange",
    "KnowledgeGraphV4",
    "V4Error",
    "PathSafetyError",
    "StoreFormatError",
    "ConcurrencyConflict",
    "RevisionConflictError",
    "IdentityConflict",
    "PlanTokenError",
    "SubscriptionError",
    "ValidationError",
    "detect_store",
    "inspect_store_path",
    "create_store",
    "open_store",
    "import_v3_graph",
    "sign_plan_token",
    "verify_plan_token",
]

EXPECTED_QUERY_SIGNATURES = {
    "state": "(self) -> '_v4_queries.GraphState'",
    "current_revisions": (
        "(self, record_ids: 'Iterable[str]') -> 'dict[str, _v4_queries.CurrentRevision | None]'"
    ),
    "get_record": (
        "(self, record_id: 'str', revision: 'int | None' = None) -> '_v4_queries.RecordSnapshot'"
    ),
    "get_records": ("(self, record_ids: 'Iterable[str]') -> 'list[_v4_queries.RecordSnapshot]'"),
    "history": (
        "(self, record_id: 'str', *, limit: 'int' = 100, "
        "before_revision: 'int | None' = None) -> '_v4_queries.HistoryResult'"
    ),
    "find_entities": (
        "(self, *, identity_keys: 'Sequence[Mapping[str, object]]' = (), "
        "namespace: 'str | None' = None, entity_type: 'str | None' = None, "
        "names: 'Sequence[str]' = (), limit: 'int' = 100) -> "
        "'list[_v4_queries.RecordSnapshot]'"
    ),
    "records_referencing": (
        "(self, target_ids: 'Iterable[str]', *, ref_kinds: "
        "'Iterable[str] | None' = None, limit: 'int' = 500) -> "
        "'list[_v4_queries.RecordSnapshot]'"
    ),
    "find_claim_surfaces": (
        "(self, *, surface_id: 'str | None' = None, family: 'str | None' = None, "
        "key: 'str | None' = None, subject_signature: 'str | None' = None, "
        "subject_ids: 'Sequence[str] | None' = None, limit: 'int' = 100) -> "
        "'list[_v4_queries.RecordSnapshot]'"
    ),
    "current_claims": (
        "(self, surface_ids: 'Iterable[str]', *, limit: 'int' = 500) -> "
        "'list[_v4_queries.RecordSnapshot]'"
    ),
    "semantic_key_owner": (
        "(self, collection: 'str', key_kind: 'str', key: 'str') -> 'str | None'"
    ),
    "search": (
        "(self, query: 'str', *, limit: 'int' = 20, collections: "
        "'Iterable[str] | None' = None, subject_ids: 'Iterable[str]' = ()) -> 'dict[str, object]'"
    ),
}


class V4SchemaAndQueryFacadeTests(unittest.TestCase):
    def test_flat_module_preserves_schema_and_public_exports(self) -> None:
        self.assertIs(v4.DDL, v4_schema.DDL)
        self.assertEqual(v4.SCHEMA_VERSION, v4_schema.SCHEMA_VERSION)
        self.assertEqual(v4.SCHEMA_USER_VERSION, v4_schema.SCHEMA_USER_VERSION)
        self.assertEqual(
            hashlib.sha256(v4.DDL.encode("utf-8")).hexdigest(),
            "e406393123dd255b25d424abef85fe919cd63c2283f2b510555672a4d181072b",
        )
        self.assertEqual(v4.__all__, EXPECTED_PUBLIC_EXPORTS)

    def test_query_method_signatures_remain_exact(self) -> None:
        observed = {
            name: str(inspect.signature(getattr(v4.KnowledgeGraphV4, name)))
            for name in EXPECTED_QUERY_SIGNATURES
        }
        self.assertEqual(observed, EXPECTED_QUERY_SIGNATURES)

    def test_facade_delegates_with_call_time_policy(self) -> None:
        expected: v4_queries.RecordSnapshot = {
            "record_id": "entity_delegated",
            "collection": "entities",
            "revision": 1,
            "watermark": 1,
            "payload_hash": "hash",
            "payload_available": True,
            "payload": {"id": "entity_delegated"},
        }
        observed_dependencies: list[v4_queries.QueryDependencies] = []

        private_parent = os.environ.get("LOCALAPPDATA") if os.name == "nt" else None
        with tempfile.TemporaryDirectory(
            prefix="kg-v4-query-test-", dir=private_parent
        ) as temporary:
            root = Path(temporary).resolve()
            set_private_path_mode(root, 0o700)
            store_path = root / "graph.sqlite3"
            with v4.create_store(store_path, plan_hmac_key=PLAN_KEY) as store:
                real_validator = v4._valid_record_id

                def delegated(
                    connection: object,
                    record_id: str,
                    revision: int | None = None,
                    *,
                    dependencies: v4_queries.QueryDependencies,
                ) -> v4_queries.RecordSnapshot:
                    self.assertIs(connection, store.connection)
                    self.assertEqual(record_id, "entity_delegated")
                    self.assertIsNone(revision)
                    observed_dependencies.append(dependencies)
                    return expected

                with (
                    mock.patch.object(
                        v4,
                        "_valid_record_id",
                        autospec=True,
                        side_effect=real_validator,
                    ) as validator,
                    mock.patch.object(
                        v4_queries,
                        "get_record",
                        autospec=True,
                        side_effect=delegated,
                    ) as query_kernel,
                ):
                    result = store.get_record("entity_delegated")

        self.assertIs(result, expected)
        query_kernel.assert_called_once()
        self.assertEqual(len(observed_dependencies), 1)
        self.assertIs(observed_dependencies[0].valid_record_id, validator)


class V4QueryConsistencyTests(V4TestCase):
    def test_relationship_matches_either_endpoint_without_expanding_scope(self) -> None:
        item = partial(change, namespace="neutral")
        link = item("partnership", collection="relations", name="Juniper link")
        # Keep the record ID out of full-text matches so the two queries exercise distinct paths.
        link["search_text"] = "Juniper"
        link["payload"].update(source_entity_id="alpha", target_entity_id="beta")
        with self.create_store() as store:
            applied(
                store,
                [
                    item("alpha", name="Aster"),
                    item("beta", name="Cedar"),
                    link,
                    item("glade", refs=[{"target_id": "alpha"}]),
                    item("marsh", refs=[{"target_id": "beta"}]),
                ],
                fingerprint="shared",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            for subject, kind, own, other, private in (
                ("alpha", "relation_source", "glade", "beta", "marsh"),
                ("beta", "relation_target", "marsh", "alpha", "glade"),
            ):
                scope = "only_" + subject
                store.subscribe("reader", {"entity_ids": [subject]}, subscription_id=scope)
                for query in ("Juniper", "partnership"):
                    with self.subTest(subject=subject, query=query):
                        rows = store.search_subscription(scope, query)["results"]
                        self.assertEqual(["partnership"], [row["record_id"] for row in rows])
                        self.assertEqual("alpha", rows[0]["payload"]["source_entity_id"])
                        self.assertEqual("beta", rows[0]["payload"]["target_entity_id"])
                with self.subTest(subject=subject):
                    links = store.records_referencing([subject], ref_kinds=[kind])
                    self.assertEqual(["partnership"], [row["record_id"] for row in links])
                    for key in (subject, own):
                        rows = store.search_subscription(scope, key)["results"]
                        self.assertIn(key, [row["record_id"] for row in rows])
                    for key in (other, private):
                        self.assertEqual([], store.search_subscription(scope, key)["results"])

    def test_unicode_name_matches_both_search_paths_with_original_spelling(self) -> None:
        with self.create_store() as store:
            applied(store, [change("venue", name="Straße Café")], fingerprint="unicode-name")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"record_ids": ["venue"]}, subscription_id="scope")
            for query in ("Straße", "STRASSE", "Café", "cafe", "venue"):
                paths = {
                    "scoped": store.search_subscription("scope", query),
                    "ranked": store.search(query),
                }
                for path, result in paths.items():
                    with self.subTest(query=query, path=path):
                        results = result["results"]
                        self.assertEqual(["venue"], [row["record_id"] for row in results])
                        self.assertEqual("Straße Café", results[0]["payload"]["name"])
            self.assertTrue(store.validate(full=True)["valid"])

    def test_original_spelling_is_one_literal_term_on_both_search_paths(self) -> None:
        words = ("İstanbul", "καΐκι", "αΰπνια", "I\u0307zmir", "a\uf900b")
        with self.create_store() as store:
            applied(
                store,
                [change("venue", name=" ".join(words)), change("fragment", name="stanbul")],
                fingerprint="original-spellings",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            for word in words:
                with self.subTest(word=word):
                    ranked = store.search(word)
                    strict = store.search_subscription("scope", word)
                    partial = store.search_subscription("scope", word + " absent", match="any")
                    for result in (ranked, strict, partial):
                        self.assertEqual(["venue"], [r["record_id"] for r in result["results"]])
                    self.assertEqual(1, len(strict["considered_terms"]))
                    self.assertEqual(
                        strict["considered_terms"], partial["results"][0]["matched_terms"]
                    )

    def test_fold_work_is_shared_across_terms_and_keeps_literal_fallbacks(self) -> None:
        with self.create_store() as store:
            applied(
                store,
                [change("venue", name="Maße Gasse Maßegaße"), change("other", name="Gaße")],
                fingerprint="bounded",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            with mock.patch.object(v4_search_terms, "_MAX_FOLD_SPELLINGS", 1):
                # One optional spelling finds Maße; the second term still finds Gasse literally.
                for query, expected in (("masse gasse", 1), ("gasse masse", 0), ("gasse Maße", 1)):
                    with self.subTest(query=query):
                        self.assertEqual(
                            expected, store.search_subscription("scope", query)["result_count"]
                        )
                ranked = store.search("masse gasse")
                self.assertEqual(["venue"], [r["record_id"] for r in ranked["results"]])
                self.assertEqual(1, store.search("masse masse")["result_count"])
            with (
                mock.patch.object(v4_search_terms, "_MAX_UNPROBED_FOLD_ALTERNATIVES", 0),
                mock.patch.object(v4_search_terms, "_MAX_FOLD_PROBES", 3),
            ):
                for read in (store.search, lambda q: store.search_subscription("scope", q)):
                    queries: list[str] = []
                    store.connection.set_trace_callback(queries.append)
                    try:
                        result = read("Maße Gasse Maßegaße")
                    finally:
                        store.connection.set_trace_callback(None)
                    probes = [sql for sql in queries if "SELECT 1 FROM records_fts" in sql]
                    self.assertEqual(3, len(probes))
                    self.assertEqual(["venue"], [r["record_id"] for r in result["results"]])

    def test_hidden_spellings_cannot_consume_a_subscriptions_fold_budget(self) -> None:
        with (
            self.create_store() as store,
            mock.patch.object(v4_search_terms, "_MAX_UNPROBED_FOLD_ALTERNATIVES", 0),
            mock.patch.object(v4_search_terms, "_MAX_FOLD_PROBES", 4),
        ):
            applied(store, [change("venue", name="Maßegaße")], fingerprint="visible")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"record_ids": ["venue", "private"]}, subscription_id="scope")
            for extra in (None, "foreign", "private"):
                if extra is not None:
                    item = change(extra, name="Massegasse")
                    item["payload"]["sensitive"] = extra == "private"
                    applied(store, [item], fingerprint=extra)
                with self.subTest(extra=extra):
                    for mode in ("all", "any"):
                        result = store.search_subscription("scope", "massegasse", match=mode)
                        self.assertEqual(["venue"], [r["record_id"] for r in result["results"]])

    def test_mislabeled_hit_uses_the_scoped_record_and_warns_even_outside_the_sample(self) -> None:
        with self.create_store() as store:
            rows = [change(f"place_{i:02}", name="Park") for i in range(32)]
            rows[11] = change("place_11", name="Copper harbor")
            applied(store, rows, fingerprint="labels")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"record_ids": ["place_11"]}, subscription_id="scope")
            search = partial(store.search_subscription, "scope")
            with store.connection:
                store.connection.execute(
                    "UPDATE records_fts SET record_id='place_12' WHERE record_id='place_11'"
                )
            before = store.connection.total_changes
            for mode, query in (
                ("all", "Copper harbor"),
                ("auto", "Copper bay"),
                ("any", "Copper bay"),
            ):
                with self.subTest(mode=mode):
                    reply = search(query, match=mode)
                    self.assertEqual(["place_11"], [r["record_id"] for r in reply["results"]])
                    self.assertIn("warnings", reply)
                    self.assertIn("incomplete", reply["warnings"][0])
                    self.assertNotIn("place_12", str(reply))
                    if mode != "all":
                        self.assertEqual(["copper"], reply["results"][0]["matched_terms"])
            self.assertEqual([], search("Park")["results"])
            self.assertEqual(before, store.connection.total_changes)
            with self.subTest(route="ranked"):
                self.assertIn("warnings", store.search("Copper"))

            # A query must not reveal displaced text via a query-dependent warning.
            with store.connection:
                store.connection.execute(
                    """UPDATE records_fts SET record_id='place_11', search_text='private pasture'
                       WHERE rowid=(SELECT rowid FROM records WHERE record_id='place_11')"""
                )
            for mode in ("all", "auto", "any"):
                with self.subTest(discarded=mode):
                    reply = search("private pasture", match=mode)
                    self.assertEqual([], reply["results"])
                    self.assertNotIn("warnings", reply)

    def test_swapped_index_rows_cannot_supply_terms_for_another_record(self) -> None:
        with self.create_store() as store:
            visible = change("visible", name="Harbor")
            applied(
                store,
                [
                    visible,
                    change("foreign", name="Violet quarry"),
                    change("garden", name="Meadow"),
                ],
                fingerprint="swap",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe(
                "reader", {"record_ids": ["visible", "garden"]}, subscription_id="scope"
            )
            search = partial(store.search_subscription, "scope")
            for label, section, text, query in (
                ("foreign", "events", visible["search_text"], "Harbor"),
                ("visible", "entities", "Violet quarry", "Violet quarry"),
                ("foreign", "entities", "Violet quarry", "Violet quarry"),
            ):
                with store.connection:
                    store.connection.execute(
                        """UPDATE records_fts SET record_id=?, collection=?, search_text=?
                           WHERE rowid=(SELECT rowid FROM records WHERE record_id='visible')""",
                        (label, section, text),
                    )
                self.assertNotIn(
                    "visible", [r["record_id"] for r in store.search(query)["results"]]
                )
                for mode in ("all", "auto", "any"):
                    with self.subTest(label=label, text=text, mode=mode):
                        reply = search(query, match=mode)
                        self.assertEqual([], reply["results"])
                        self.assertIn("incomplete", reply["warnings"][0])
                        self.assertEqual(reply["warnings"], search("absent").get("warnings"))
            self.assertEqual("visible", search("visible")["results"][0]["record_id"])
            # A stronger false match may fill an entire small window. Check that
            # reselecting admits the weaker eligible hit instead of just dropping it.
            with mock.patch.object(v4_queries, "_SEARCH_WINDOW", 1):
                for mode in ("auto", "any"):
                    reply = search("Violet quarry meadow", match=mode, limit=1)
                    self.assertEqual(["garden"], [r["record_id"] for r in reply["results"]])
                    self.assertEqual(["meadow"], reply["results"][0]["matched_terms"])
                    self.assertFalse(reply["truncated"])

    def test_missing_index_rows_warn_and_a_rescue_copy_can_be_repaired(self) -> None:
        with self.create_store() as store:
            applied(store, [change("venue", name="Harbor")], fingerprint="rescue")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"entity_ids": ["venue"]}, subscription_id="scope")
            self.assertNotIn("warnings", store.search_subscription("scope", "absent"))
            before = store.state()
            with store.connection:
                store.connection.execute("DELETE FROM records_fts")
            self.assertFalse(store.validate(full=True)["valid"])
            self.assertIn("warnings", store.search("Harbor"))
            miss = store.search_subscription("scope", "Harbor")
            self.assertFalse(miss["truncated"])
            self.assertEqual(0, miss["result_count"])
            self.assertIn("incomplete", miss["warnings"][0])
            self.assertEqual(1, store.search_subscription("scope", "venue")["result_count"])
            path = self.root / "rescue.sqlite3"
            manifest = store.backup(path)
            self.assertEqual("mismatch", manifest["index_documents"])
            self.assertEqual("not_checked", manifest["canonical_validation"])
            self.assertEqual("not_run", manifest["restore_rehearsal"])
            self.assertEqual(manifest["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            with v4.open_store(path, plan_hmac_key=FIXTURE_PLAN_KEY) as restored:
                self.assertEqual(before, restored.state())
                v4_cli._reindex_store(restored)
                self.assertTrue(restored.validate(full=True)["valid"])
                found = restored.search_subscription("scope", "Harbor")
                self.assertEqual(1, found["result_count"])
                self.assertNotIn("warnings", found)
            self.assertEqual(before, store.state())
            self.assertIn("warnings", store.search("Harbor"))

    def test_interior_index_loss_warns_when_both_ends_are_intact(self) -> None:
        with self.create_store() as store:
            rows = [change(f"entry_{i}", name="Harbor") for i in range(200)]
            applied(store, rows, fingerprint="interior")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"record_ids": ["entry_100"]}, subscription_id="scope")
            self.assertEqual(1, store.search_subscription("scope", "Harbor")["result_count"])
            with store.connection:
                store.connection.execute("DELETE FROM records_fts WHERE rowid BETWEEN 9 AND 192")
            ranked = store.search("Harbor")
            self.assertEqual(16, ranked["result_count"])
            self.assertIn("warnings", ranked)
            miss = store.search_subscription("scope", "Harbor")
            self.assertEqual([], miss["results"])
            self.assertFalse(miss["truncated"])
            self.assertEqual(ranked["warnings"], miss["warnings"])
            self.assertFalse(store.validate(full=True)["valid"])

    def test_reindex_preserves_searchable_legacy_custom_documents_and_records(self) -> None:
        with self.create_store() as store:
            item = change("venue", name="Café")
            item["search_text"] = "Straße"
            applied(store, [item], fingerprint="custom-document")
            before = store.get_record("venue")
            state = store.state()
            self.assertEqual(
                "Straße",
                store.connection.execute("SELECT search_text FROM records_fts").fetchone()[0],
            )
            self.assertTrue(store.validate(full=True)["valid"])
            self.assertEqual(1, store.search("STRASSE")["result_count"])

            with store.connection:
                store.connection.execute("UPDATE records_fts SET search_text='strasse'")
            self.assertFalse(store.validate(full=True)["valid"])
            self.assertEqual("rebuilt", v4_cli._reindex_store(store)["status"])
            self.assertEqual(1, store.search("STRASSE")["result_count"])
            self.assertEqual(0, store.search("cafe")["result_count"])
            self.assertEqual(before, store.get_record("venue"))
            self.assertEqual(state, store.state())
            self.assertEqual(
                "Straße",
                store.connection.execute("SELECT search_text FROM records_fts").fetchone()[0],
            )
            self.assertTrue(store.validate(full=True)["valid"])

    def test_v3_imported_name_matches_casefolded_query_and_preserves_payload(self) -> None:
        graph = v3.blank_graph()
        graph["entities"] = [change("venue", name="Straße Café")["payload"]]
        digest = hashlib.sha256(canonical_v3_bytes(graph)).hexdigest()
        with v4.import_v3_graph(graph, self.store_path, digest, plan_hmac_key=PLAN_KEY) as store:
            self.assertEqual(1, store.search("STRASSE")["result_count"])
            self.assertEqual(graph["entities"], [store.get_record("venue")["payload"]])
            self.assertTrue(store.validate(full=True)["valid"])

    def test_sharp_s_matches_mixed_spellings_in_phrases_and_prefixes(self) -> None:
        with self.create_store() as store:
            names = {
                "mixed": "Straßegasse Nußmaßstab",
                "upper": "STRAẞEGASSE NUSSMAẞSTAB",
                "separate": "Strassegasse unrelated Nussmassstab",
                "near": "Strasegasse Nussmassstab",
            }
            applied(store, [change(k, name=v) for k, v in names.items()], fingerprint="spellings")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            phrase = "STRASSEGASSE-NUSSMASSSTAB"
            self.assertEqual(
                {"mixed", "upper"},
                {r["record_id"] for r in store.search(phrase)["results"]},
            )
            self.assertEqual(
                ["mixed", "upper"],
                [r["record_id"] for r in store.search_subscription("scope", phrase)["results"]],
            )
            for prefix, expected in (
                ("stras*", set(names)),
                ("strass*", {"mixed", "upper", "separate"}),
            ):
                with self.subTest(prefix=prefix):
                    results = store.search_subscription("scope", prefix)["results"]
                    self.assertEqual(expected, {r["record_id"] for r in results})

    def test_partial_matches_count_each_folded_term_once(self) -> None:
        with self.create_store() as store:
            applied(
                store,
                [
                    change("both", name="Straße Strasse"),
                    change("winner", name="Straße Café"),
                    change("foreign", name="Strasse Café"),
                ],
                fingerprint="partial",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"record_ids": ["winner", "both"]}, subscription_id="scope")
            result = store.search_subscription("scope", "STRASSE Café", match="any")
            self.assertEqual(
                [("winner", ["strasse", "café"]), ("both", ["strasse"])],
                [(r["record_id"], r["matched_terms"]) for r in result["results"]],
            )

    def test_ligatures_match_full_words_and_prefixes_ending_inside_the_fold(self) -> None:
        with self.create_store() as store:
            applied(
                store,
                [change("venue", name="Coﬃn ﬁnal ﬂow ﬀoo")],
                fingerprint="ligatures",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            for query in ("COFFIN", "coﬃn", "final", "flow", "ffoo"):
                with self.subTest(query=query):
                    self.assertEqual(1, store.search(query)["result_count"])
                    self.assertEqual(1, store.search_subscription("scope", query)["result_count"])
            self.assertEqual(1, store.search_subscription("scope", "coff*")["result_count"])

    def test_long_mixed_sharp_s_token_finds_existing_spelling(self) -> None:
        with self.create_store() as store:
            name = "aßss" * 48
            applied(store, [change("mixed", name=name)], fingerprint="many-folds")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            for query in (name, name.upper()):
                with self.subTest(query=query):
                    self.assertEqual(1, store.search(query)["result_count"])
                    self.assertEqual(1, store.search_subscription("scope", query)["result_count"])

    def test_long_ranked_tokens_keep_native_matching_and_scoped_limit_counts_input(self) -> None:
        long_name = "a" * 2_000 + "ß" * 5
        scoped_name = "a" * 1_995 + "ß" * 5
        with self.create_store() as store:
            applied(
                store,
                [
                    change("native", name=long_name.casefold()),
                    change("variant", name=long_name),
                    change("scoped", name=scoped_name),
                ],
                fingerprint="long-terms",
            )
            ranked = store.search(long_name.casefold())
            self.assertEqual(["native"], [row["record_id"] for row in ranked["results"]])
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            scoped = store.search_subscription("scope", scoped_name)
            self.assertEqual(["scoped"], [row["record_id"] for row in scoped["results"]])

    def test_subscription_prefix_search_requires_all_terms_and_preserves_literal_queries(
        self,
    ) -> None:
        with self.create_store() as store:
            applied(
                store,
                [
                    change("approval", name="Harborstudio café owner's logo approval"),
                    change("approved", name="Harborside café owners' logo approved"),
                    change("other", name="Harborstudio palette proposed"),
                ],
                fingerprint="prefix-terms",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            before = store.state()
            cases: tuple[tuple[str, list[str]], ...] = (
                ("harbor* logo approv*", ["approval", "approved"]),
                ('"café" logo approv*', ["approval", "approved"]),
                ("HARBOR* logo approved", ["approved"]),
                ("owner's logo approv*", ["approval"]),
                ("owners' logo approv*", ["approved"]),
                ("harborſide* logo approv*", ["approved"]),
                ("harbor* palette approv*", []),
                ("harbor* logo approved*", ["approved"]),
                ("harbor logo", []),
                ("logo OR approval", []),
            )
            for query, expected in cases:
                with self.subTest(query=query):
                    result = store.search_subscription("scope", query)
                    self.assertEqual(expected, [r["record_id"] for r in result["results"]])
            self.assertEqual(before, store.state())

    def test_subscription_prefix_search_rejects_malformed_wildcards(self) -> None:
        with self.create_store() as store:
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            for query in (
                "*",
                "abc*",
                "*harbor",
                "har*bor",
                "harbor**",
                "harbor*tail",
                '"harbor*"',
                "'harbor*'",
                '"logo harbor* approval"',
                '"logo harbor*',
                "'owner's logo harbor*",
                "'logo harbor* approval'",
                "harbor.*",
                "harbor-*",
                "harbor:*",
                "café*",
                "harbor* OR *",
                "harbor*;",
                "(harbor*)",
                'harbor*"',
                " ".join(f"term{i}*" for i in range(33)),
            ):
                with self.subTest(query=query), self.assertRaises(ValueError):
                    store.search_subscription("scope", query)
            self.assertEqual([], store.search_subscription("scope", "abcd*")["results"])

    def test_subscription_prefix_search_filters_hidden_and_foreign_matches_before_limit(
        self,
    ) -> None:
        with self.create_store() as store:
            applied(store, [change("visible", name="Logo approval")], fingerprint="visible-prefix")
            hidden = [change(f"hidden_{i}", name="Logo approved") for i in range(30)]
            for item in hidden:
                item["payload"]["sensitive"] = True
            erased = change("erased", name="Logo approved")
            erased["payload"]["lifecycle"] = "tombstoned"
            applied(store, [*hidden, erased], fingerprint="hidden-prefix")
            applied(
                store,
                [change(f"foreign_{i}", name="Logo approved") for i in range(30)],
                fingerprint="foreign-prefix",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe(
                "reader",
                {"record_ids": ["visible", "erased", *[f"hidden_{i}" for i in range(30)]]},
                subscription_id="scope",
            )
            result = store.search_subscription("scope", "logo approv*", limit=1)
            self.assertEqual(["visible"], [r["record_id"] for r in result["results"]])
            self.assertFalse(result["truncated"])

    def test_collection_fold_probes_preserve_selection_order_and_cutoff(self) -> None:
        with self.create_store() as store:
            applied(
                store,
                [
                    change("a", name="Stra\u00dfe \u0130stanbul"),
                    change("b", name="Strasse"),
                    change("other", collection="events", name="Stra\u00dfe"),
                ],
                fingerprint="fold",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"collections": ["entities"]}, subscription_id="collection")
            store.subscribe("reader", {"record_ids": ["a", "b"]}, subscription_id="pair")
            for term in (
                "stra*",
                "stras*",
                "STRASSE",
                "Stra\u00dfe",
                "\u0130stanbul",
                "a",
                "other",
                "absent",
            ):
                with self.subTest(term=term):
                    result = store.search_subscription("collection", term, limit=1)
                    reference = store.search_subscription("pair", term, limit=1)
                    self.assertEqual(result, {**reference, "subscription_id": "collection"})
                    if term == "stras*":
                        self.assertTrue(result["truncated"])
                        self.assertEqual(result["results"][0]["record_id"], "a")

    def test_collection_filters_request_match_first_spelling_probes(self) -> None:
        with self.create_store() as store:
            applied(
                store,
                [
                    change("a", name="Staffing"),
                    change("b", name="Staffing"),
                    change("extra", collection="events", name="Staffing"),
                    change("foreign", collection="events", name="Staffing"),
                ],
                fingerprint="staffing",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe(
                "reader",
                {"collections": ["entities"], "record_ids": ["extra"]},
                subscription_id="mixed",
            )
            store.subscribe("reader", {"record_ids": ["a"]}, subscription_id="single")
            scoped = partial(store.search_subscription, query="staffing")
            section = partial(store.search, "staffing", collections=["entities"])
            cases = (
                ("mixed", lambda: scoped("mixed"), {"a", "b", "extra"}, True),
                ("section", section, {"a", "b"}, True),
                ("section and subject", lambda: section(subject_ids=["a"]), {"a"}, True),
                ("single", lambda: scoped("single"), {"a"}, False),
            )
            for case, read, expected, match_first in cases:
                with self.subTest(case=case):
                    statements: list[str] = []
                    store.connection.set_trace_callback(statements.append)
                    try:
                        result = read()
                    finally:
                        store.connection.set_trace_callback(None)
                    self.assertEqual(expected, {row["record_id"] for row in result["results"]})
                    # Check the requested join constraint, independent of SQLite's chosen plan.
                    probes = [s for s in statements if "SELECT 1 FROM records_fts" in s]
                    self.assertEqual({match_first}, {"CROSS JOIN" in s for s in probes})

    def test_subscription_search_uses_existing_selector_union_semantics(self) -> None:
        with self.create_store() as store:
            applied(
                store,
                [
                    change("subject", name="Logo project"),
                    change("linked", name="Logo approval", refs=[{"target_id": "subject"}]),
                    change("unlinked", name="Logo task"),
                ],
                fingerprint="selector-fixture",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            cases: tuple[tuple[dict[str, object], list[str]], ...] = (
                ({"record_ids": ["subject"]}, ["subject"]),
                ({"entity_ids": ["subject"]}, ["linked", "subject"]),
                ({"collections": ["entities"]}, ["linked", "subject", "unlinked"]),
                ({"discovery_kinds": ["reusable_lesson"]}, ["linked", "subject", "unlinked"]),
                ({"discovery_kinds": ["no-matching-kind"]}, []),
                ({"all": True}, ["linked", "subject", "unlinked"]),
                ({"record_ids": ["subject"], "entity_ids": ["subject"]}, ["linked", "subject"]),
            )
            for i, (selector, expected) in enumerate(cases):
                with self.subTest(selector=selector):
                    scope = f"scope_{i}"
                    store.subscribe("reader", selector, subscription_id=scope)
                    result = store.search_subscription(scope, "logo")
                    self.assertEqual(expected, [r["record_id"] for r in result["results"]])

    def test_subject_uses_current_labels_and_the_fact_subject_before_limiting(self) -> None:
        with self.create_store() as store:
            self._create_current_claim(store)
            store.register_consumer("reader", agent_id="agent", task_id="task")
            for scope, ids in {
                "both": ["claim_one", "entity_subject"],
                "claim": ["claim_one"],
                "person": ["entity_subject"],
            }.items():
                store.subscribe("reader", {"record_ids": ids}, subscription_id=scope)
            alias = change("entity_subject", name="Maya")
            alias["payload"].update(aliases=["Mimí"], source_tier="explicit_user_statement")
            applied(store, [alias], fingerprint="renamed", expected_revisions={"entity_subject": 1})
            self.assertEqual([], store.search_subscription("both", "Mimí state")["results"])
            person = store.search_subscription("person", "mIMI\u0301", match="subject")
            self.assertEqual(["entity_subject"], [r["record_id"] for r in person["results"]])
            # A nickname added later can find the readable identity on its own.
            # Its presence cannot add a match to a claim-only subscription.
            for mode in ("auto", "all"):
                topic = store.search_subscription("both", "mIMI\u0301", match=mode)
                self.assertEqual(["entity_subject"], [r["record_id"] for r in topic["results"]])
                self.assertEqual(
                    [], store.search_subscription("claim", "Mimí", match=mode)["results"]
                )
            self.assertEqual([], store.search_subscription("person", "Mimi")["results"])
            for scope, name, facet in (
                ("person", "Mimí", "state"),
                ("claim", "Mimí", "state"),
                ("both", "Mimi", "state"),
                ("both", "Mimí", "state unknown"),
                ("both", "Mim", "state"),
            ):
                with self.subTest(scope=scope, name=name, facet=facet):
                    self.assertEqual(
                        [],
                        store.search_subscription(scope, name, match="subject", facet=facet)[
                            "results"
                        ],
                    )
            actual = store.search_subscription(
                "both", "Mimí", match="subject", facet="state", limit=1
            )
            self.assertEqual("subject", actual["match_mode"])
            self.assertEqual([], actual["considered_terms"])
            [fact] = actual["results"]
            self.assertEqual("claim_one", fact["record_id"])
            self.assertEqual(
                {"record_id": "entity_subject", "revision": 2, "name": "Maya", "basis": "alias"},
                fact["matched_subject"],
            )
            for args in (
                {"match": "auto", "facet": "state"},
                {"match": "subject", "order": "history"},
                {"order": "recent"},
                {"match": "subject", "facet": " "},
                {"match": "subject", "facet": "x" * 513},
            ):
                with self.subTest(args=args), self.assertRaises(ValueError):
                    store.search_subscription("both", "Mimí", **args)
            # The old name is still an alias, but its first evidence has no tier.
            self.assertEqual(
                "unconfirmed_subject",
                store.search_subscription("both", "Subject", match="subject")["match_mode"],
            )
            self.assertEqual("rebuilt", v4_cli._reindex_store(store)["status"])
            self.assertEqual(
                actual,
                store.search_subscription("both", "Mimí", match="subject", facet="state", limit=1),
            )
            backup = self.root / "earlier.sqlite3"
            store.backup(backup)
            with v4.open_store(backup, readonly=True) as prior:
                self.assertEqual(
                    actual,
                    prior.search_subscription(
                        "both", "Mimí", match="subject", facet="state", limit=1
                    ),
                )
            alias["payload"]["aliases"] = []
            applied(store, [alias], fingerprint="removed", expected_revisions={"entity_subject": 2})
            self.assertEqual([], store.search_subscription("both", "Mimí")["results"])
            for label in ("Subject", "Mimí"):
                self.assertEqual(
                    [], store.search_subscription("both", label, match="subject")["results"]
                )

    def test_a_strong_claim_cannot_confirm_an_inferred_nickname(self) -> None:
        with self.create_store() as store:
            self._create_current_claim(store)
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            item = change("entity_subject", name="Subject")
            item["payload"]["aliases"] = ["Mimi"]
            for revision, tier in enumerate(("assistant_inference", "explicit_user_statement"), 1):
                item["payload"]["name"] = "May" if revision == 1 else "Maya"
                item["payload"]["source_tier"] = tier
                applied(
                    store, [item], fingerprint=tier, expected_revisions={"entity_subject": revision}
                )
                result = store.search_subscription("scope", "Mimi", match="subject", facet="state")
                self.assertEqual([], store.search_subscription("scope", "Mimi")["results"])
                self.assertEqual(
                    ("unconfirmed_subject", []), (result["match_mode"], result["results"])
                )
            # The inferred primary name became an alias in the stronger rename.
            self.assertEqual(
                "unconfirmed_subject",
                store.search_subscription("scope", "May", match="subject", facet="state")[
                    "match_mode"
                ],
            )

    def test_subject_ties_never_select_the_first_visible_match(self) -> None:
        with self.create_store() as store:
            people = [
                change(key, name=key) for key in ("a_hidden", "b_private", "c_maya", "d_maya")
            ]
            for person in people:
                person["payload"].update(aliases=["Mimi"], source_tier="explicit_user_statement")
            people[1]["payload"]["sensitive"] = True
            applied(store, people, fingerprint="twins")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            for scope, ids in {"two": ["c_maya", "d_maya"], "one": ["b_private", "c_maya"]}.items():
                store.subscribe("reader", {"record_ids": ids}, subscription_id=scope)
            alone = store.search_subscription("one", "Mimi", match="subject", limit=1)
            self.assertEqual(["c_maya"], [r["record_id"] for r in alone["results"]])
            topic = store.search_subscription("one", "Mimi")
            self.assertEqual(["c_maya"], [r["record_id"] for r in topic["results"]])
            self.assertEqual([], store.search_subscription("two", "Mimi", limit=1)["results"])
            for offset in (0, 1):
                tied = store.search_subscription(
                    "two", "Mimi", match="subject", limit=1, offset=offset
                )
                self.assertEqual(
                    ("ambiguous_subject", [], False),
                    (tied["match_mode"], tied["results"], tied["truncated"]),
                )
            self.assertTrue(store.validate(full=True)["valid"])

    def test_subject_never_follows_redirects_or_treats_index_text_as_identity(self) -> None:
        with self.create_store() as store:
            self._create_current_claim(store)
            item = change("entity_subject", name="Maya")
            item["payload"].update(aliases=["Mimi"], source_tier="explicit_user_statement")
            applied(
                store,
                [change("target"), change("reason", collection="sources"), item],
                fingerprint="alias",
                expected_revisions={"entity_subject": 1},
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe(
                "reader", {"record_ids": ["entity_subject", "claim_one"]}, subscription_id="scope"
            )
            store.subscribe("reader", {"record_ids": ["claim_one"]}, subscription_id="limited")
            # Reproduce material recorded with an early alias by the semantic writer.
            prior = store.get_record("claim_one")
            applied(
                store,
                [
                    {
                        "record_id": "claim_one",
                        "collection": "claims",
                        "payload": prior["payload"],
                        "search_text": "Mimi state",
                        "semantic_keys": [current_claim_key("surface_one")],
                    }
                ],
                fingerprint="early",
                expected_revisions={"claim_one": 1},
            )
            self.assertEqual(1, store.search_subscription("limited", "Mimi state")["result_count"])
            self.assertEqual(
                [],
                store.search_subscription("limited", "Mimi", match="subject", facet="state")[
                    "results"
                ],
            )
            self.assertEqual(
                1,
                store.search_subscription("scope", "Mimi", match="subject", facet="state")[
                    "result_count"
                ],
            )
            item["payload"].update(
                lifecycle="redirected", redirect_to="target", redirect_source_ref="reason"
            )
            applied(store, [item], fingerprint="redirect", expected_revisions={"entity_subject": 2})
            visible = store.search_subscription("scope", "Mimi")["results"]
            self.assertEqual(["claim_one"], [row["record_id"] for row in visible])
            for facet in (None, "state"):
                result = store.search_subscription("scope", "Mimi", match="subject", facet=facet)
                self.assertEqual([], result["results"])
                self.assertNotIn("target", str(result))
            self.assertTrue(store.validate(full=True)["valid"])

    def test_exact_nickname_follows_an_exact_id_without_duplicating_text_hits(self) -> None:
        with self.create_store() as store:
            person = change("jo", name="Josephine")
            person["payload"].update(aliases=["Josie"], source_tier="explicit_user_statement")
            person["search_text"] = "Josephine Josie"
            note = partial(change, collection="events", name="Josie")
            applied(store, [person, note("Josie"), note("event")], fingerprint="id-clash")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            search = partial(store.search_subscription, "scope", "Josie", limit=1)
            for offset, expected in enumerate(("Josie", "jo", "event")):
                page = search(offset=offset)
                self.assertEqual([expected], [item["record_id"] for item in page["results"]])
                self.assertEqual(offset < 2, page["truncated"])
            named = note("meeting")
            named["payload"]["source_tier"] = "explicit_user_statement"
            applied(store, [named], fingerprint="confirmed-title")
            page = search(limit=4)
            self.assertEqual(
                ["Josie", "jo", "meeting", "event"], [r["record_id"] for r in page["results"]]
            )

    def test_subscription_search_literal_terms_unicode_caps_and_stable_order(self) -> None:
        with self.create_store() as store:
            applied(store, [change("first", name="Café logo approved")], fingerprint="first")
            applied(store, [change("second", name="Café logo proposed")], fingerprint="second")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            self.assertEqual(
                ["first"],
                [
                    r["record_id"]
                    for r in store.search_subscription("scope", '"café" approved')["results"]
                ],
            )
            self.assertEqual([], store.search_subscription("scope", "logo OR approved")["results"])
            result = store.search_subscription("scope", "logo", limit=1)
            self.assertEqual(["second"], [r["record_id"] for r in result["results"]])
            self.assertTrue(result["truncated"])
            applied(
                store, [change("foreign", name="first logo approved")], fingerprint="exact-priority"
            )
            result = store.search_subscription("scope", "first", limit=1)
            self.assertEqual(["first"], [r["record_id"] for r in result["results"]])
            for query in (
                "",
                " " * 20,
                "!@#$",
                "x" * 2001,
                " ".join(f"term{i}" for i in range(33)),
            ):
                with self.subTest(query=query), self.assertRaises(ValueError):
                    store.search_subscription("scope", query)
            for limit in (0, 101, True):
                with self.subTest(limit=limit), self.assertRaises(ValueError):
                    store.search_subscription("scope", "logo", limit=limit)

    def test_current_topic_returns_the_named_event_before_later_mentions(self) -> None:
        with self.create_store() as store:
            event = partial(change, collection="events")
            target = event("crossing", name="Juniper Pass", value="Use the south gate.")
            target["payload"]["source_tier"] = "explicit_user_statement"
            applied(store, [target], fingerprint="access")
            mentions = [
                event(f"log_{i:02}", name=f"Shift {i}", value="Meet after the Juniper Pass tour.")
                for i in range(80)
            ]
            hidden = event("hidden", name="Juniper Pass")
            hidden["payload"].update(sensitive=True, source_tier="explicit_user_statement")
            applied(store, [*mentions, hidden], fingerprint="shifts")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"collections": ["events"]}, subscription_id="scope")
            search = partial(store.search_subscription, "scope", "JUNIPER   pass")
            page = search(match="auto")["results"]
            self.assertEqual("crossing", page[0]["record_id"])
            self.assertEqual("Use the south gate.", page[0]["payload"]["summary"])
            whole = page + search(offset=10, limit=90)["results"]
            self.assertEqual(search(limit=100)["results"], whole)
            self.assertEqual(
                [m["record_id"] for m in mentions], [r["record_id"] for r in whole[1:]]
            )
            self.assertEqual("log_00", search(order="history")["results"][0]["record_id"])
            self.assertEqual("log_00", search(match="any")["results"][0]["record_id"])

    def test_current_topic_prefers_a_confirmed_name_only_when_unique_in_scope(self) -> None:
        with self.create_store() as store:
            site = change("site", name="Mica Library")
            other = change("elsewhere", name="Mica Library", namespace="client_beta")
            for record in (site, other):
                record["payload"]["source_tier"] = "explicit_user_statement"
            applied(store, [site, other], fingerprint="places")
            mention = change("visit", collection="events", name="Visit Mica Library")
            applied(store, [mention], fingerprint="visit")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"record_ids": ["site", "visit"]}, subscription_id="one")
            store.subscribe("reader", {"all": True}, subscription_id="both")
            search = partial(store.search_subscription, query="Mica Library", limit=1)
            self.assertEqual("site", search("one")["results"][0]["record_id"])
            self.assertEqual("visit", search("both")["results"][0]["record_id"])

    def test_exact_title_does_not_promote_tentative_work_over_accepted_work(self) -> None:
        with self.create_store() as store:
            title = "Dock survey"
            records = []
            for key, collection, status, authority, tier in (
                ("draft", "decisions", "proposed", "candidate", "explicit_user_statement"),
                ("idea", "open_loops", "open", "candidate", "explicit_user_statement"),
                ("guess", "events", "recorded", None, "assistant_inference"),
                ("dispute", "events", "disputed", None, "explicit_user_statement"),
            ):
                item = change(key, collection=collection, name=title)
                item["payload"].update(status=status, authority_state=authority, source_tier=tier)
                records.append(item)
            applied(store, records, fingerprint="drafts")
            choice = change("plan", collection="decisions", name="Proceed with dock survey")
            choice["payload"].update(
                status="accepted", authority_state="accepted", source_tier="explicit_user_statement"
            )
            applied(store, [choice], fingerprint="accepted")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            for item in records:
                key = item["record_id"]
                with self.subTest(key=key):
                    store.subscribe("reader", {"record_ids": ["plan", key]}, subscription_id=key)
                    results = store.search_subscription(key, title)["results"]
                    self.assertEqual(["plan", key], [row["record_id"] for row in results])

    def test_search_makes_room_for_distinct_evidence_and_pages_the_repeats(self) -> None:
        with self.create_store() as store:
            entry = partial(change, collection="events", name="Harbor delivery")
            applied(
                store, [entry("agreement", value="Courier confirmed Tuesday")], fingerprint="old"
            )
            series = [
                entry(f"scan_{i}", value=f"Parcel {i} has arrived at the distribution center")
                for i in range(13)
            ]
            applied(store, series, fingerprint="scans")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            for match in ("all", "any"):
                search = partial(store.search_subscription, "scope", "Harbor", match=match)
                page = search(limit=3)
                ids = [r["record_id"] for r in page["results"]]
                self.assertEqual(["scan_0", "scan_1", "agreement"], ids)
                self.assertEqual(page["results"][:2], search(limit=2)["results"])
                self.assertTrue(page["truncated"])
                tail = search(offset=3, limit=11)
                self.assertFalse(tail["truncated"])
                whole = page["results"] + tail["results"]
                self.assertEqual(search(limit=100)["results"], whole)
                self.assertCountEqual(
                    ["agreement", *(row["record_id"] for row in series)],
                    [row["record_id"] for row in whole],
                )
            # The same number of matching words can identify different parcels.
            numbered = store.search_subscription("scope", "Harbor 10 11 12 Tuesday", match="any")
            self.assertEqual(
                ["scan_10", "scan_11", "scan_12", "agreement"],
                [r["record_id"] for r in numbered["results"][:4]],
            )
            for bad in (True, -1, 101):
                with self.assertRaises(ValueError):
                    search(offset=bad)

    def test_topic_reuses_only_verified_repeats_with_the_same_evidence(self) -> None:
        with self.create_store() as store:
            report = partial(change, collection="decisions", name="Dock repairs")
            template = "Review {} of the rail at the west dock"
            reports = [report(f"log_{i:02}", value=template.format(i)) for i in range(18)]
            for item in reports:
                item["payload"].update(status="accepted", source_tier="explicit_user_statement")
            applied(store, reports, fingerprint="reports")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            search = partial(store.search_subscription, "scope", "dock repairs", limit=20)
            with mock.patch.object(
                v4_queries, "_update_pattern", wraps=v4_queries._update_pattern
            ) as normalize:
                page = search()
            self.assertEqual(
                [x["record_id"] for x in reports], [x["record_id"] for x in page["results"]]
            )
            self.assertEqual(3, normalize.call_count)

            # Same words, even the same status, do not establish the same authority.
            reports[9]["payload"]["authority_state"] = "accepted"
            reports[10]["payload"]["source_tier"] = "assistant_inference"
            reports[11]["payload"]["summary"] = template.format("11.50")
            reports[12]["payload"]["summary"] = template.format("12-14")
            reports[13]["payload"]["summary"] = template.format("13B")
            reports[14]["payload"]["summary"] = template.format("14").replace("west", "east")
            reports[15]["payload"]["title"] = "Dock repairs postponed"
            reports[16]["payload"]["status"] = "proposed"
            for item in reports:
                item["search_text"] = item["payload"]["title"] + " " + item["payload"]["summary"]
                item["expected_revision"] = 1
            applied(store, reports, fingerprint="distinct")
            ids = [x["record_id"] for x in search()["results"]]
            self.assertEqual(["log_00", "log_01", *(f"log_{i:02}" for i in range(9, 17))], ids[:10])
            self.assertCountEqual([x["record_id"] for x in reports], ids)

    def test_current_topic_keeps_one_of_each_update_pair_before_an_older_decision(self) -> None:
        with self.create_store() as store:
            entry = partial(change, collection="decisions", name="Stage lighting")
            applied(store, [entry("decision", value="Use amber bulbs")], fingerprint="design")
            updates = [
                entry(f"report_{i}", value=f"The {side} rig passed check {i}.")
                for i, side in enumerate(("west", "east", "center") * 2)
            ]
            applied(store, updates, fingerprint="checks")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            search = partial(store.search_subscription, "scope", "stage lighting", limit=4)
            self.assertEqual(
                ["report_0", "report_1", "report_2", "decision"],
                [r["record_id"] for r in search()["results"]],
            )
            self.assertEqual(
                ["report_3", "report_4", "report_5"],
                [r["record_id"] for r in search(offset=4)["results"]],
            )

    def test_topic_makes_room_for_one_open_thread_among_newer_mentions(self) -> None:
        with self.create_store() as store:
            cases = (
                ("a_unmarked", "open", None, "explicit_user_statement", True),
                ("accepted", "open", "accepted", "explicit_user_statement", True),
                ("suggested", "open", "candidate", "explicit_user_statement", False),
                ("done", "resolved", "accepted", "explicit_user_statement", False),
                ("guess", "open", "accepted", "assistant_inference", False),
            )
            loops = []
            for key, status, authority, tier, _ in cases:
                loop = change(
                    key, collection="open_loops", name="Bay tour", value="Send the boarding passes"
                )
                loop["payload"].update(status=status, source_tier=tier)
                if authority:
                    loop["payload"]["authority_state"] = authority
                if key == "accepted":
                    # The semantic capture writer omits lifecycle for accepted loops.
                    del loop["payload"]["lifecycle"]
                loops.append(loop)
            applied(store, loops, fingerprint="promises")
            notes = [change(f"log_{i:02}", collection="events", name="Bay tour") for i in range(14)]
            applied(store, notes, fingerprint="conversation")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            for key, _, _, _, promoted in cases:
                with self.subTest(key=key):
                    store.subscribe(
                        "reader",
                        {"record_ids": [key], "collections": ["events"]},
                        subscription_id=key,
                    )
                    search = partial(store.search_subscription, key, "bay tour")
                    page = search(limit=3)["results"] + search(offset=3, limit=1)["results"]
                    tail = [key, "log_02"] if promoted else ["log_02", "log_03"]
                    self.assertEqual(["log_00", "log_01", *tail], [r["record_id"] for r in page])
                    if promoted:
                        past = search(order="history", limit=3)["results"]
                        self.assertEqual("log_02", past[2]["record_id"])
            # At the same watermark, the unmarked item sorts before the accepted one.
            store.subscribe("reader", {"all": True}, subscription_id="both")
            best = store.search_subscription("both", "bay tour", limit=4)["results"]
            self.assertEqual(
                ["log_00", "log_01", "accepted", "log_02"], [r["record_id"] for r in best]
            )

    def test_current_topic_surfaces_a_confirmed_decision_alongside_open_work(self) -> None:
        with self.create_store() as store:
            item = partial(change, name="Market delivery")
            decision = partial(item, collection="decisions")
            choices = []
            for key, status, authority, tier in (
                ("carrier", "accepted", "accepted", "explicit_user_statement"),
                ("draft", "proposed", "accepted", "explicit_user_statement"),
                ("guess", "accepted", "accepted", "assistant_inference"),
                ("pending", "accepted", "candidate", "explicit_user_statement"),
                ("route", "accepted", "accepted", "validated_structured_candidate"),
                ("van", "accepted", "accepted", "explicit_user_statement"),
            ):
                choice = decision(key, value=f"Compare {key} against the current route")
                choice["payload"].update(status=status, authority_state=authority, source_tier=tier)
                del choice["payload"]["lifecycle"]
                choices.append(choice)
            # The earlier accepted choice sorts before both newer ones by ID.
            applied(store, choices[:1], fingerprint="earlier")
            promise = item("pickup", collection="open_loops", value="Book a driver")
            promise["payload"].update(
                status="open", authority_state="accepted", source_tier="explicit_user_statement"
            )
            applied(store, [*choices[1:], promise], fingerprint="work")
            reports = [item(f"log_{i}", collection="events") for i in range(8)]
            applied(store, reports, fingerprint="chatter")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            for key, scope, expected in (
                ("all", {"all": True}, ["pickup", "route"]),
                ("no_loop", {"collections": ["events", "decisions"]}, ["route", "log_2"]),
                (
                    "limited",
                    {"collections": ["events"], "record_ids": ["draft"]},
                    ["log_2", "log_3"],
                ),
            ):
                with self.subTest(scope=key):
                    store.subscribe("reader", scope, subscription_id=key)
                    search = partial(store.search_subscription, key, "market delivery")
                    head = search(limit=4)["results"]
                    self.assertEqual(["log_0", "log_1", *expected], [r["record_id"] for r in head])
                    self.assertEqual(
                        head, search(limit=3)["results"] + search(offset=3, limit=1)["results"]
                    )
                    past = search(order="history", limit=4)["results"]
                    self.assertEqual([f"log_{i}" for i in range(4)], [r["record_id"] for r in past])

    def test_recurring_series_cannot_fill_a_topic_search_with_only_recent_templates(self) -> None:
        with self.create_store() as store:
            entry = partial(change, collection="events", name="Quarterly inventory")
            applied(
                store, [entry("first", value="The staging room was proposed")], fingerprint="first"
            )
            agreement = change("approved", collection="decisions", name="Quarterly inventory")
            agreement["payload"].update(
                status="accepted", authority_state="accepted", source_tier="explicit_user_statement"
            )
            applied(store, [agreement], fingerprint="approval")
            # An uncommon past decision is still stale, even among recurring reports.
            retired = change("retired", collection="decisions", name="Quarterly inventory")
            retired["payload"].update(status="superseded", superseded_by="approved")
            applied(store, [retired], fingerprint="replacement")
            for batch in range(6):
                reports = [
                    entry(
                        f"scan_{batch}_{i:02}",
                        value=f"Zone {i % 8}A checked shelf {i}. No changes recorded.",
                    )
                    for i in range(90)
                ]
                applied(store, reports, fingerprint=f"reports_{batch}")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            search = partial(store.search_subscription, "scope", "quarterly inventory")
            self.assertEqual(
                ["scan_5_00", "scan_5_01", "approved", "first"],
                [r["record_id"] for r in search(limit=4)["results"]],
            )
            first = search(limit=100)
            next_page = search(limit=100, offset=100)
            self.assertEqual("retired", search(order="history", limit=1)["results"][0]["record_id"])
            self.assertTrue(next_page["truncated"])
            self.assertEqual(
                200, len({r["record_id"] for r in first["results"] + next_page["results"]})
            )

            # A series of settled work must not obscure the earlier decision.
            settled = [
                change(
                    f"done_{i}",
                    collection="open_loops",
                    name="Quarterly inventory",
                    value=f"Completed review {i} of this warehouse",
                )
                for i in range(3)
            ]
            for loop in settled:
                loop["payload"]["status"] = "resolved"
            applied(store, settled, fingerprint="settled")
            self.assertEqual("retired", search(order="history", limit=3)["results"][2]["record_id"])

    def test_topic_search_distinguishes_replaced_evidence_before_paging(self) -> None:
        with self.create_store() as store:
            item = partial(change, name="Timber gate")
            current = item("repair", collection="events", value="Consult the archive")
            past = item("archive", collection="events")
            past["payload"]["lifecycle"] = "superseded"
            canceled = item("canceled", collection="open_loops")
            canceled["payload"]["status"] = "superseded"
            resolved = item("resolved", collection="open_loops")
            resolved["payload"]["status"] = "resolved"
            applied(store, [current], fingerprint="current")
            applied(store, [past, canceled, resolved], fingerprint="past")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            for match in ("all", "any"):
                search = partial(store.search_subscription, "scope", "Timber gate", match=match)
                self.assertEqual("repair", search(limit=1)["results"][0]["record_id"])
                self.assertEqual("archive", search(offset=1)["results"][0]["record_id"])
                self.assertEqual(
                    ["archive", "canceled", "resolved", "repair"],
                    [r["record_id"] for r in search(order="history")["results"]],
                )
            self.assertEqual(
                "archive", store.search_subscription("scope", "archive")["results"][0]["record_id"]
            )

    def test_recurring_reports_do_not_demote_effective_claims_or_stronger_ties(self) -> None:
        with self.create_store() as store:
            date = "2099-01-01T00:00:00Z"
            applied(store, [change("port")], fingerprint="location")
            surface = change("dock", collection="claim_surfaces", namespace="port", name="Harbor")
            applied(store, [surface], fingerprint="subject")
            claim = partial(change, collection="claims", namespace="dock", name="Harbor")
            older = claim("d_now", value="Pier")
            older["payload"].update(
                lifecycle="superseded", active=False, valid_to=date, superseded_by="e_future"
            )
            future = claim("e_future", value="Marina")
            future["payload"]["valid_from"] = date
            past = change("b_past", collection="decisions", name="Harbor permits")
            past["payload"].update(status="superseded", superseded_by="c_next")
            items = [
                change("a_one", name="Harbor permits"),
                change("a_two", name="Harbor permits"),
                past,
                change("c_next", collection="decisions", name="Harbor permits"),
                older,
                future,
                *(
                    change(
                        f"report_{i}",
                        collection="events",
                        name="Harbor",
                        value=f"Received report {i} from the dock",
                    )
                    for i in range(3)
                ),
            ]
            applied(store, items, fingerprint="schedule")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            rows = store.search_subscription("scope", "Harbor permits", match="any")["results"]
            ids = [row["record_id"] for row in rows]
            self.assertLess(ids.index("c_next"), ids.index("b_past"))
            # Better term coverage still wins over a weaker match in a different series.
            self.assertLess(ids.index("b_past"), ids.index("d_now"))
            self.assertLess(ids.index("d_now"), ids.index("e_future"))

    def test_partial_search_prefers_confirmed_decisions_and_open_work_within_a_tie(self) -> None:
        with self.create_store() as store:
            decision = change("decision", collection="decisions", name="Harbor terms")
            owed = [
                change(
                    f"owed_{i}",
                    collection="open_loops",
                    name="Harbor follow-up",
                    value=f"Send the revised invoice for {i} today",
                )
                for i in range(3)
            ]
            for item in [decision, *owed]:
                # A generic capture carries status and authority without lifecycle.
                item["payload"].pop("lifecycle")
                item["payload"].update(
                    status="accepted" if item is decision else "open",
                    authority_state="accepted",
                    source_tier="explicit_user_statement",
                )
            applied(store, [decision, *owed], fingerprint="agreement")
            stale = change("stale", collection="decisions", name="Harbor terms")
            stale["payload"].update(
                status="superseded",
                authority_state="accepted",
                source_tier="explicit_user_statement",
                superseded_by="decision",
            )
            proposed = change("proposed", collection="decisions", name="Harbor terms")
            proposed["payload"].update(
                status="proposed",
                authority_state="candidate",
                source_tier="explicit_user_statement",
            )
            applied(
                store,
                [
                    change("comment", name="Harbor"),
                    change("full", name="Harbor vendor"),
                    stale,
                    proposed,
                ],
                fingerprint="new",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            rows = store.search_subscription("scope", "Harbor vendor", match="any")["results"]
            self.assertEqual(
                ["full", "decision", "owed_0", "owed_1", "owed_2", "comment", "proposed", "stale"],
                [r["record_id"] for r in rows],
            )
            self.assertEqual(["harbor"], rows[1]["matched_terms"])
            self.assertEqual("superseded", cast(dict[str, object], rows[-1]["payload"])["status"])

    def test_subscription_search_finds_old_approval_without_recent_context_replacement(
        self,
    ) -> None:
        with self.create_store() as store:
            approved = change("approval_old", name="Logo approved")
            approved["payload"]["authority_state"] = "accepted"
            applied(store, [approved], fingerprint="old-approval")
            applied(
                store,
                [change(f"activity_{i}", name="Meeting notes") for i in range(20)],
                fingerprint="recent-activity",
            )
            applied(
                store,
                [change(f"other_{i}", name="Logo approved") for i in range(150)],
                fingerprint="foreign-matches",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe(
                "reader",
                {"record_ids": ["approval_old", *[f"activity_{i}" for i in range(20)]]},
                subscription_id="scope",
                start_watermark=0,
            )
            before = store.state()
            context = store.context_pack("scope", max_items=3)
            result = store.search_subscription("scope", "logo approved", limit=1)
            self.assertNotIn("approval_old", str(context["records"]))
            self.assertEqual(["approval_old"], [r["record_id"] for r in result["results"]])
            self.assertEqual(
                "accepted",
                cast(dict[str, object], result["results"][0]["payload"])["authority_state"],
            )
            self.assertEqual(context, store.context_pack("scope", max_items=3))
            self.assertEqual(before, store.state())

    def test_subscription_search_enforces_scope_and_privacy_before_exact_ids_and_limits(
        self,
    ) -> None:
        with self.create_store() as store:
            hidden = change("hidden", name="Logo approved")
            hidden["payload"]["sensitive"] = True
            unavailable = change("erased", name="Logo approved")
            unavailable["payload"]["lifecycle"] = "redacted"
            applied(store, [change("visible", name="Logo approved")], fingerprint="visible")
            applied(store, [hidden, unavailable], fingerprint="hidden")
            applied(store, [change("foreign", name="Logo approved")], fingerprint="foreign")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe(
                "reader",
                {"record_ids": ["visible", "hidden", "erased"]},
                subscription_id="scope",
                start_watermark=0,
            )
            result = store.search_subscription("scope", "logo approved", limit=1)
            self.assertEqual(["visible"], [r["record_id"] for r in result["results"]])
            for query in ("hidden", "erased", "foreign", "no-such-memory"):
                with self.subTest(query=query):
                    result = store.search_subscription("scope", query)
                    self.assertEqual([], result["results"])
                    self.assertEqual(0, result["result_count"])
                    self.assertFalse(result["truncated"])

    def test_subscription_search_auto_keeps_strict_results_and_ranks_partial_matches(
        self,
    ) -> None:
        with self.create_store() as store:
            applied(
                store,
                [change("r_parser", name="Run the fixture suite before parser changes")],
                fingerprint="a",
            )
            applied(store, [change("r_notes", name="Parser meeting notes")], fingerprint="b")
            applied(store, [change("r_logo", name="Logo approved")], fingerprint="c")
            applied(store, [change("r_other", name="Unrelated palette")], fingerprint="d")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            before = store.state()

            strict = store.search_subscription("scope", "logo approved")
            auto = store.search_subscription("scope", "logo approved", match="auto")
            self.assertEqual(strict, auto)
            self.assertEqual("all_terms", auto["match_mode"])
            self.assertEqual(["logo", "approved"], auto["considered_terms"])
            self.assertNotIn("matched_terms", auto["results"][0])

            question = "What should happen before changing the parser?"
            self.assertEqual([], store.search_subscription("scope", question)["results"])
            partial = store.search_subscription("scope", question, match="auto")
            self.assertEqual("any_terms", partial["match_mode"])
            self.assertEqual(["happen", "changing", "parser"], partial["considered_terms"])
            self.assertEqual(
                [("r_notes", ["parser"]), ("r_parser", ["parser"])],
                [(r["record_id"], r["matched_terms"]) for r in partial["results"]],
            )
            self.assertFalse(partial["truncated"])

            ranked = store.search_subscription(
                "scope", "parser fixture suite palette", match="auto"
            )
            self.assertEqual(
                [
                    ("r_parser", ["parser", "fixture", "suite"]),
                    ("r_other", ["palette"]),
                    ("r_notes", ["parser"]),
                ],
                [(r["record_id"], r["matched_terms"]) for r in ranked["results"]],
            )
            limited = store.search_subscription(
                "scope", "parser fixture suite palette", match="any", limit=1
            )
            self.assertEqual(["r_parser"], [r["record_id"] for r in limited["results"]])
            self.assertTrue(limited["truncated"])
            self.assertEqual(before, store.state())

    def test_subscription_partial_search_bounds_modes_terms_and_prefixes(self) -> None:
        with self.create_store() as store:
            applied(
                store,
                [
                    change("one", name="Harborstudio logo approval"),
                    change("two", name="Harborside palette proposed"),
                ],
                fingerprint="fixture",
            )
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")
            for match in ("", "fuzzy", "ALL", "or"):
                with self.subTest(match=match), self.assertRaises(ValueError):
                    store.search_subscription("scope", "logo", match=match)
            # A one-term query has no partial form, and function words alone rank nothing.
            for match in ("auto", "any"):
                with self.subTest(match=match):
                    self.assertEqual(
                        [], store.search_subscription("scope", "missing", match=match)["results"]
                    )
            empty = store.search_subscription("scope", "what is the", match="any")
            self.assertEqual(
                ("any_terms", [], []),
                (empty["match_mode"], empty["considered_terms"], empty["results"]),
            )
            self.assertEqual(
                "all_terms",
                store.search_subscription("scope", "what is the", match="auto")["match_mode"],
            )
            # Explicit prefixes keep their rules and count as one term.
            prefixed = store.search_subscription("scope", "harbor* approv* teal", match="auto")
            self.assertEqual(
                [("one", ["harbor*", "approv*"]), ("two", ["harbor*"])],
                [(r["record_id"], r["matched_terms"]) for r in prefixed["results"]],
            )
            with self.assertRaises(ValueError):
                store.search_subscription("scope", "abc* logo", match="any")
            # Existing strict expectations that the forgiving mode deliberately changes.
            for query in ("harbor* palette approv*", "harbor logo", "logo OR approval"):
                with self.subTest(query=query):
                    self.assertEqual([], store.search_subscription("scope", query)["results"])
                    self.assertNotEqual(
                        [], store.search_subscription("scope", query, match="auto")["results"]
                    )

    def test_subscription_partial_search_enforces_scope_and_privacy_before_limits(self) -> None:
        with self.create_store() as store:
            applied(store, [change("visible", name="Logo sketch")], fingerprint="visible")
            hidden = [change(f"hidden_{i}", name="Logo approved teal final") for i in range(30)]
            for item in hidden:
                item["payload"]["sensitive"] = True
            erased = change("erased", name="Logo approved teal final")
            erased["payload"]["lifecycle"] = "tombstoned"
            redacted = change("redacted", name="Logo approved teal final")
            redacted["payload"]["lifecycle"] = "redacted"
            applied(store, [*hidden, erased, redacted], fingerprint="hidden")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe(
                "reader",
                {
                    "record_ids": [
                        "visible",
                        "erased",
                        "redacted",
                        *[f"hidden_{i}" for i in range(30)],
                    ]
                },
                subscription_id="scope",
            )
            baseline = store.search_subscription(
                "scope", "logo approved teal final", match="auto", limit=1
            )
            self.assertEqual(
                [("visible", ["logo"])],
                [(r["record_id"], r["matched_terms"]) for r in baseline["results"]],
            )
            self.assertFalse(baseline["truncated"])
            # Out-of-scope records that match every term change neither membership nor order.
            applied(
                store,
                [change(f"foreign_{i}", name="Logo approved teal final") for i in range(150)],
                fingerprint="foreign",
            )
            after = store.search_subscription(
                "scope", "logo approved teal final", match="auto", limit=1
            )
            self.assertEqual(baseline["results"], after["results"])
            self.assertFalse(after["truncated"])
            for query in ("hidden_3 approved", "erased teal", "foreign_7 final"):
                with self.subTest(query=query):
                    self.assertEqual(
                        [], store.search_subscription("scope", query, match="any")["results"]
                    )

    def test_subscription_search_preserves_snapshot_across_concurrent_revision(self) -> None:
        with self.create_store() as store:
            applied(store, [change("record", name="Before")], fingerprint="before")
            store.register_consumer("reader", agent_id="agent", task_id="task")
            store.subscribe("reader", {"all": True}, subscription_id="scope")

        def write(writer: v4.KnowledgeGraphV4) -> None:
            applied(
                writer,
                [change("record", name="After")],
                fingerprint="after",
                expected_revisions={"record": 1},
            )

        with v4.open_store(
            self.store_path, readonly=True, plan_hmac_key=FIXTURE_PLAN_KEY
        ) as reader:
            original = reader.get_records
            with scheduled_commit(self.store_path, write) as pause:

                def get_then_pause(ids: Iterable[str]) -> list[v4_queries.RecordSnapshot]:
                    records = original(ids)
                    pause()
                    return records

                with mock.patch.object(reader, "get_records", side_effect=get_then_pause):
                    result = reader.search_subscription("scope", "Before")
            self.assertEqual(1, result["watermark"])
            self.assertEqual(1, result["results"][0]["revision"])
            self.assertFalse(reader.connection.in_transaction)
            self.assertEqual([], reader.search_subscription("scope", "Before")["results"])

    def test_candidate_selection_and_record_loading_share_a_snapshot(self) -> None:
        for method in ("find_entities", "records_referencing", "find_claim_surfaces"):
            with self.subTest(method=method):
                path = self.root / f"{method}.sqlite3"
                with self.create_store(path) as store:
                    applied(store, [change("entity_subject")], fingerprint="subject")
                    candidate = (
                        change(
                            "surface_one",
                            collection="claim_surfaces",
                            namespace="entity_subject",
                            name="state",
                            semantic_keys=[surface_key("test", "state", ["entity_subject"])],
                        )
                        if method == "find_claim_surfaces"
                        else change(
                            "entity_one", name="Before", refs=[{"target_id": "entity_subject"}]
                        )
                    )
                    applied(store, [candidate], fingerprint="candidate-before")

                def write(
                    writer: v4.KnowledgeGraphV4, candidate: dict[str, object] = candidate
                ) -> None:
                    applied(
                        writer,
                        [candidate],
                        fingerprint="candidate-after",
                        expected_revisions={str(candidate["record_id"]): 1},
                    )

                with v4.open_store(path, readonly=True, plan_hmac_key=FIXTURE_PLAN_KEY) as reader:
                    original = reader.get_records
                    with scheduled_commit(path, write) as pause:

                        def pause_then_get(
                            ids: Iterable[str],
                            original: Callable[
                                [Iterable[str]], list[v4_queries.RecordSnapshot]
                            ] = original,
                        ) -> list[v4_queries.RecordSnapshot]:
                            pause()
                            return original(ids)

                        with mock.patch.object(reader, "get_records", side_effect=pause_then_get):
                            if method == "find_entities":
                                records = reader.find_entities(names=["Before"])
                            elif method == "records_referencing":
                                records = reader.records_referencing(["entity_subject"])
                            else:
                                records = reader.find_claim_surfaces(surface_id="surface_one")
                    self.assertEqual(
                        {record["record_id"]: record["revision"] for record in records}[
                            str(candidate["record_id"])
                        ],
                        1,
                    )
                    self.assertFalse(reader.connection.in_transaction)

    def test_plan_token_read_set_and_basis_share_a_snapshot(self) -> None:
        with self.create_store() as store:
            applied(store, [change("entity_one")], fingerprint="plan-before")

        def write(writer: v4.KnowledgeGraphV4) -> None:
            applied(
                writer,
                [change("entity_one")],
                fingerprint="plan-after",
                expected_revisions={"entity_one": 1},
            )

        with v4.open_store(
            self.store_path, readonly=True, plan_hmac_key=FIXTURE_PLAN_KEY
        ) as reader:
            original = reader.current_revisions
            with scheduled_commit(self.store_path, write) as pause:

                def revisions_then_pause(
                    ids: Iterable[str],
                ) -> dict[str, v4_queries.CurrentRevision | None]:
                    revisions = original(ids)
                    pause()
                    return revisions

                with mock.patch.object(
                    reader, "current_revisions", side_effect=revisions_then_pause
                ):
                    token = reader.create_plan_token(["entity_one"], fingerprint="snapshot")
            decoded = v4.verify_plan_token(token, FIXTURE_PLAN_KEY)
            self.assertEqual(decoded["basis_watermark"], 1)
            self.assertEqual(cast(list[dict[str, object]], decoded["read_set"])[0]["revision"], 1)

    def test_validation_uses_one_logical_snapshot(self) -> None:
        with self.create_store() as store:
            applied(store, [change("entity_one")], fingerprint="validation-before")

        def write(writer: v4.KnowledgeGraphV4) -> None:
            applied(writer, [change("entity_two")], fingerprint="validation-after")

        with v4.open_store(
            self.store_path, readonly=True, plan_hmac_key=FIXTURE_PLAN_KEY
        ) as reader:
            original = reader.state
            with scheduled_commit(self.store_path, write) as pause:

                def state_then_pause() -> v4_queries.GraphState:
                    state = original()
                    pause()
                    return state

                with mock.patch.object(reader, "state", side_effect=state_then_pause):
                    result = reader.validate(full=True)
            self.assertTrue(result["valid"], result["errors"])
            self.assertEqual(cast(dict[str, object], result["state"])["watermark"], 1)

    def test_search_records_and_watermark_share_a_snapshot(self) -> None:
        with self.create_store() as store:
            applied(store, [change("entity_one", name="Before")], fingerprint="search-before")

        def write(writer: v4.KnowledgeGraphV4) -> None:
            applied(
                writer,
                [change("entity_one", name="After")],
                fingerprint="search-after",
                expected_revisions={"entity_one": 1},
            )

        with v4.open_store(
            self.store_path, readonly=True, plan_hmac_key=FIXTURE_PLAN_KEY
        ) as reader:
            self.assertEqual(reader.connection.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            original = reader.get_records
            with scheduled_commit(self.store_path, write) as pause:

                def get_then_pause(ids: Iterable[str]) -> list[v4_queries.RecordSnapshot]:
                    records = original(ids)
                    pause()
                    return records

                with mock.patch.object(reader, "get_records", side_effect=get_then_pause):
                    result = reader.search("entity_one")
            self.assertEqual(result["watermark"], 1)
            records = cast(list[v4_queries.RecordSnapshot], result["results"])
            self.assertEqual([record["revision"] for record in records], [1])
            self.assertFalse(reader.connection.in_transaction)
            fresh = reader.search("entity_one")
            self.assertEqual(fresh["watermark"], 2)
            self.assertEqual(
                [
                    record["revision"]
                    for record in cast(list[v4_queries.RecordSnapshot], fresh["results"])
                ],
                [2],
            )

    def test_get_records_remains_on_one_snapshot_during_a_concurrent_commit(self) -> None:
        with self.create_store() as reader:
            applied(
                reader,
                [
                    change("entity_one", name="One before"),
                    change("entity_two", name="Two before"),
                ],
                fingerprint="query-snapshot-before",
            )
            with v4.open_store(self.store_path, plan_hmac_key=FIXTURE_PLAN_KEY) as writer:
                original_load_json = v4_queries._load_json
                writer_committed = False

                def load_after_concurrent_commit(value: str) -> v4_queries.JsonValue:
                    nonlocal writer_committed
                    if not writer_committed:
                        writer_committed = True
                        applied(
                            writer,
                            [
                                change("entity_one", name="One after"),
                                change("entity_two", name="Two after"),
                            ],
                            fingerprint="query-snapshot-after",
                            expected_revisions={"entity_one": 1, "entity_two": 1},
                        )
                    return original_load_json(value)

                with mock.patch.object(
                    v4_queries,
                    "_load_json",
                    side_effect=load_after_concurrent_commit,
                ):
                    records = reader.get_records(["entity_one", "entity_two"])

            self.assertTrue(writer_committed)
            self.assertEqual([item["revision"] for item in records], [1, 1])
            payloads = [cast(dict[str, v4_queries.JsonValue], item["payload"]) for item in records]
            self.assertEqual([item["name"] for item in payloads], ["One before", "Two before"])
            self.assertEqual(
                [item["revision"] for item in reader.get_records(["entity_one", "entity_two"])],
                [2, 2],
            )

    def test_current_claims_uses_the_authoritative_registry(self) -> None:
        with self.create_store() as store:
            self._create_current_claim(store)
            self.assertEqual(
                [item["record_id"] for item in store.current_claims(["surface_one"])],
                ["claim_one"],
            )
            store.connection.execute(
                "DELETE FROM claim_current_registry WHERE surface_id=?",
                ("surface_one",),
            )
            store.connection.commit()

            self.assertEqual(store.current_claims(["surface_one"]), [])

    def test_current_claims_requires_the_current_record_lifecycle(self) -> None:
        with self.create_store() as store:
            self._create_current_claim(store)
            store.connection.execute(
                "UPDATE records SET lifecycle=? WHERE record_id=?",
                ("superseded", "claim_one"),
            )
            store.connection.commit()

            self.assertEqual(store.current_claims(["surface_one"]), [])

    def _create_current_claim(self, store: v4.KnowledgeGraphV4) -> None:
        applied(
            store,
            [change("entity_subject", namespace="client_alpha", name="Subject")],
            fingerprint="query-claim-subject",
        )
        applied(
            store,
            [
                change(
                    "surface_one",
                    collection="claim_surfaces",
                    namespace="entity_subject",
                    name="state",
                    semantic_keys=[surface_key("test", "state", ["entity_subject"])],
                )
            ],
            fingerprint="query-claim-surface",
        )
        applied(
            store,
            [
                change(
                    "claim_one",
                    collection="claims",
                    namespace="surface_one",
                    name="state",
                    value="one",
                    semantic_keys=[current_claim_key("surface_one")],
                )
            ],
            fingerprint="query-claim-current",
        )


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Behavioral contracts for the typed, read-only graph application service."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import NoReturn, cast
from unittest import mock

import knowledge_graph_v4 as v4  # noqa: E402
from tedd_knowledge_graph.v4_application_contracts import (  # noqa: E402
    BrainStatusRequest,
    FoldCandidatesRequest,
    GraphReadError,
    GraphReadErrorCategory,
    GraphReadScope,
    GraphReadSession,
    JsonObject,
    PullChangesRequest,
    ReadScopeKind,
    RecallContextRequest,
    ReviewAnswersRequest,
    ReviewQueueRequest,
    SearchMemoryRequest,
)
from tedd_knowledge_graph.v4_application_service import (  # noqa: E402
    ErrorClassifier,
    GraphReadDependencies,
    GraphReadService,
    GraphReadStore,
    OpenReadStore,
    ReadAuthorityMode,
    ResultSanitizer,
)
from tedd_knowledge_graph.v4_backend_error_mapping import classify_graph_backend_error  # noqa: E402
from tedd_knowledge_graph.v4_review_answers import (  # noqa: E402
    Answer,
    AnswersDocument,
    StoredRecord,
)

from tests.support.graph_cases import (  # noqa: E402
    PLAN_KEY,
    V4TestCase,
    applied,
    change,
    scheduled_commit,  # noqa: E402
)

PATH_CASES = (
    "/Users/example/Library/Application Support/tedd/graph.sqlite",
    "/custom/graphs/client-brain.sqlite",
    r"C:\Users\Example\Application Data\tedd\graph.sqlite",
    r"\\example-host\private share\tedd\graph.sqlite",
)


class _ReadOnlyOpener:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.calls: list[tuple[Path, bool, bytes | str | None]] = []

    def __call__(
        self,
        path: Path,
        *,
        readonly: bool,
        plan_hmac_key: bytes | str | None,
    ) -> contextlib.AbstractContextManager[GraphReadStore]:
        self.calls.append((path, readonly, plan_hmac_key))
        return cast(
            contextlib.AbstractContextManager[GraphReadStore],
            v4.open_store(path, readonly=readonly, plan_hmac_key=plan_hmac_key),
        )


class _WriteFailingReadStore:
    """A read surface that makes accidental write dispatch immediately observable."""

    readonly = True

    def __init__(self) -> None:
        self.read_calls: list[str] = []

    def read_snapshot(self) -> contextlib.AbstractContextManager[None]:
        return contextlib.nullcontext()

    def state(self) -> Mapping[str, object]:
        self.read_calls.append("state")
        return {"watermark": 4, "store_id": "fixture"}

    def search(
        self,
        query: str,
        *,
        limit: int = 100,
        collections: Iterable[str] | None = None,
        subject_ids: Iterable[str] = (),
    ) -> Mapping[str, object]:
        self.read_calls.append("search")
        return {"query": query, "watermark": 4, "result_count": 0, "results": []}

    def mutation_feed(
        self,
        since_watermark: int,
        *,
        through_watermark: int | None = None,
        cursor: str | None = None,
        limit: int = 100,
        selector: Mapping[str, object] | None = None,
    ) -> Mapping[str, object]:
        self.read_calls.append("mutation_feed")
        return {
            "since_watermark": since_watermark,
            "snapshot_watermark": 4,
            "returned_count": 0,
            "complete": True,
            "next_cursor": None,
            "changes": [],
        }

    def consumer_status(self, consumer_id: str) -> Mapping[str, object]:
        self.read_calls.append("consumer_status")
        return {"consumer_id": consumer_id, "found": True}

    def subscription_identity(self, subscription_id: str) -> Mapping[str, object] | None:
        self.read_calls.append("subscription_identity")
        return {
            "subscription_id": subscription_id,
            "consumer_id": "consumer_alpha",
            "agent_id": "agent_alpha",
            "task_id": "task_alpha",
            "active": True,
        }

    def context_pack(
        self, subscription_id: str, *, max_items: int = 100, max_chars: int = 50_000
    ) -> Mapping[str, object]:
        self.read_calls.append("context_pack")
        return {"subscription_id": subscription_id, "records": []}

    def context_decisions(
        self,
        subscription_id: str,
        *,
        before: int,
        checks: Sequence[str],
        max_chars: int,
        decision_ids: tuple[str, ...] | None = None,
    ) -> tuple[list[str], list[Mapping[str, object]]]:
        self.read_calls.append("context_decisions")
        return [], []

    def search_subscription(
        self,
        subscription_id: str,
        query: str,
        *,
        limit: int = 10,
        match: str = "all",
        facet: str | None = None,
        offset: int = 0,
        order: str = "current",
    ) -> Mapping[str, object]:
        self.read_calls.append("search_subscription")
        return {"subscription_id": subscription_id, "results": [], "truncated": False}

    def review_loops(self, subscription_id: str, **_options: object) -> Mapping[str, object]:
        self.read_calls.append("review_loops")
        return {"subscription_id": subscription_id, "items": [], "truncated": False}

    def preferences(self, subscription_id: str) -> Mapping[str, object]:
        self.read_calls.append("preferences")
        return {
            "label": "stated preferences, with dates",
            "items": [],
            "truncated": False,
            "omitted": False,
        }

    def current_state(self, subscription_id: str) -> Mapping[str, object]:
        self.read_calls.append("current_state")
        return {
            "label": "current claims, with dates",
            "items": [],
            "truncated": False,
            "omitted": False,
        }

    def context_waiting(
        self, subscription_id: str, *, oldest: int | None, packed_items: int, max_chars: int
    ) -> tuple[Mapping[str, object], tuple[str, ...] | None]:
        self.read_calls.append("waiting_summary")
        return {
            "commitments": {
                "unfinished": 0,
                "overdue": 0,
                "unassigned": 0,
                "agent_owned": 0,
                "named_owner": 0,
            },
            "proposals": {"undecided": 0, "older_than_days": 30, "older": 0},
            "notes": {"unfolded": 0},
        }, None

    def review_queue(self, subscription_id: str, *, limit: int = 20) -> Mapping[str, object]:
        self.read_calls.append("review_queue")
        return {"subscription_id": subscription_id, "limit": limit}

    def fold_candidates(
        self,
        subscription_id: str,
        *,
        subject_id: str | None = None,
        family: str | None = None,
        limit: int = 20,
    ) -> Mapping[str, object]:
        self.read_calls.append("fold_candidates")
        return {"subscription_id": subscription_id, "subject_id": subject_id, "family": family}

    def scoped_records(
        self, subscription_id: str, record_ids: Iterable[str]
    ) -> Mapping[str, StoredRecord]:
        self.read_calls.append("scoped_records")
        return {
            record_id: {
                "collection": "decisions",
                "revision": 1,
                "payload": {
                    "id": record_id,
                    "title": "Synthetic proposal",
                    "decided_at": "2026-01-03T12:00:00+00:00",
                    "entity_refs": ["entity_project"],
                    "status": "proposed",
                    "authority_state": "candidate",
                },
            }
            for record_id in record_ids
        }

    def create_plan_token(self, record_ids: Iterable[str], *, fingerprint: str) -> str:
        self.read_calls.append("create_plan_token")
        return "read-only-token"

    def inbox(
        self,
        subscription_id: str,
        *,
        limit: int = 100,
        cursor: str | None = None,
        through_watermark: int | None = None,
    ) -> Mapping[str, object]:
        self.read_calls.append("inbox")
        return {"subscription_id": subscription_id, "changes": [], "ack_token": "read-only-token"}

    def ack(self, *_: object, **__: object) -> NoReturn:
        raise AssertionError("read service must never acknowledge")

    def register_consumer(self, *_: object, **__: object) -> NoReturn:
        raise AssertionError("read service must never register a consumer")

    def subscribe(self, *_: object, **__: object) -> NoReturn:
        raise AssertionError("read service must never create a subscription")

    def apply_changes(self, *_: object, **__: object) -> NoReturn:
        raise AssertionError("read service must never mutate records")


class _SingleStoreOpener:
    def __init__(self, store: GraphReadStore) -> None:
        self.store = store
        self.calls: list[tuple[Path, bool, bytes | str | None]] = []

    def __call__(
        self,
        path: Path,
        *,
        readonly: bool,
        plan_hmac_key: bytes | str | None,
    ) -> contextlib.AbstractContextManager[GraphReadStore]:
        self.calls.append((path, readonly, plan_hmac_key))
        return cast(
            contextlib.AbstractContextManager[GraphReadStore], contextlib.nullcontext(self.store)
        )


class GraphReadServiceTests(V4TestCase):
    def test_subscription_context_reports_overdue_selection_even_when_empty(self) -> None:
        self._seed()
        result = self._service().recall_context(
            RecallContextRequest(
                session=self._subscription_session(),
                scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
            )
        )
        self.assertIn("overdue", result.payload)
        overdue = result.payload["overdue"]
        assert isinstance(overdue, dict)
        self.assertEqual(overdue["items"], [])

    def test_context_fitting_matches_exhaustive_prefixes_and_signs_only_delivered_rows(
        self,
    ) -> None:
        from knowledge_graph_v4_integration import sanitize_review_safe_value
        from tedd_knowledge_graph import v4_application_service

        self._seed()
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            applied(
                store,
                [
                    change(
                        f"row_{i:03}",
                        name=f"City \u6771 /Users/example/reports/{i}" if i % 4 else "Long" * 35,
                    )
                    for i in range(80)
                ],
                fingerprint="overflow",
            )
        session = GraphReadSession(
            agent_id="agent_beta", task_id="task_beta", run_id="run", consumer_id="consumer_beta"
        )
        scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_beta")
        for signed, budget in ((False, 12500), (False, 25000), (False, 50000), (True, 12500)):
            with (
                self.subTest(signed=signed, budget=budget),
                mock.patch.object(v4, "utc_now", return_value="2026-09-07T12:00:00Z"),
            ):
                sanitizer = mock.Mock(
                    side_effect=sanitize_review_safe_value if not signed else lambda value: value
                )
                service = self._service(sanitizer=sanitizer)
                request = RecallContextRequest(
                    session=session,
                    scope=scope,
                    max_items=100,
                    max_chars=budget,
                    plan_fingerprint="test" if signed else None,
                )
                result = service.recall_context(request).payload
                passes = sanitizer.call_count
                sanitizer.reset_mock()
                with mock.patch.object(v4_application_service, "_record_ceiling", return_value=100):
                    reference = service.recall_context(request).payload
                self.assertEqual(result, reference)
                self.assertLessEqual(len(json.dumps(result, ensure_ascii=False)), budget)
                if budget == 25000:
                    self.assertLess(passes, sanitizer.call_count)
                if signed:
                    token = v4.verify_plan_token(str(result["plan_token"]), PLAN_KEY)
                    read_set = token["read_set"]
                    records = result["records"]
                    assert isinstance(read_set, list) and isinstance(records, list)
                    self.assertEqual(
                        {r["record_id"] for r in read_set},
                        {r["record_id"] for r in records if isinstance(r, dict)},
                    )
                else:
                    self.assertNotIn("/reports/", str(result))

    def test_subscription_context_never_returns_an_oversized_first_record(self) -> None:
        self._seed()
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            applied(
                store,
                [change("record_alpha", name="Synthetic description " * 100, expected_revision=1)],
                fingerprint="oversized-context-record",
            )
        result = self._service().recall_context(
            RecallContextRequest(
                session=self._subscription_session(),
                scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                max_chars=1_000,
            )
        )
        self.assertLessEqual(len(json.dumps(result.payload, ensure_ascii=False)), 1_000)

    def test_subscription_context_refuses_budgets_that_cannot_fit_metadata(self) -> None:
        self._seed()
        for budget in (1, 10, 100):
            with self.subTest(budget=budget), self.assertRaises(GraphReadError) as raised:
                self._service().recall_context(
                    RecallContextRequest(
                        session=self._subscription_session(),
                        scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                        max_chars=budget,
                    )
                )
            self.assertEqual(raised.exception.category, GraphReadErrorCategory.INVALID_REQUEST)

    def test_malformed_prefix_is_invalid_request_not_corrupt_data(self) -> None:
        self._seed()
        with self.assertRaises(GraphReadError) as raised:
            self._service().search_memory(
                SearchMemoryRequest(
                    self._subscription_session(),
                    GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                    query="record**",
                )
            )
        self.assertEqual(GraphReadErrorCategory.INVALID_REQUEST, raised.exception.category)

    def test_search_rejects_an_undeclared_match_mode_before_reading(self) -> None:
        self._seed()
        with self.assertRaises(GraphReadError) as raised:
            self._service().search_memory(
                SearchMemoryRequest(
                    self._subscription_session(),
                    GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                    query="record_alpha",
                    match="fuzzy",
                )
            )
        self.assertEqual(GraphReadErrorCategory.INVALID_REQUEST, raised.exception.category)

    def test_search_rejects_invalid_order_and_offset_before_reading(self) -> None:
        self._seed()
        for match, offset, order in (
            ("auto", -1, "current"),
            ("all", True, "current"),
            ("any", 101, "current"),
            ("auto", 0, "invalid"),
            ("subject", 0, "history"),
        ):
            with self.subTest(match=match, offset=offset, order=order):
                with self.assertRaises(GraphReadError) as raised:
                    self._service().search_memory(
                        SearchMemoryRequest(
                            self._subscription_session(),
                            GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                            query="record_alpha",
                            match=match,
                            offset=offset,
                            order=order,
                        )
                    )
                self.assertEqual(GraphReadErrorCategory.INVALID_REQUEST, raised.exception.category)

    def test_search_uses_exact_subscription_owner_and_never_widens_scope(self) -> None:
        self._seed()
        service = self._service()
        scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha")
        result = service.search_memory(
            SearchMemoryRequest(self._subscription_session(), scope, query="record_alpha")
        )
        self.assertEqual("search_memory", result.operation)
        self.assertEqual(1, result.payload["result_count"])
        for session in (
            GraphReadSession("agent_alpha", "task_alpha", None, "consumer_beta"),
            GraphReadSession("agent_beta", "task_alpha", None, "consumer_alpha"),
            GraphReadSession("agent_alpha", "task_beta", None, "consumer_alpha"),
        ):
            with self.subTest(session=session), self.assertRaises(GraphReadError):
                service.search_memory(SearchMemoryRequest(session, scope, query="record_alpha"))
        with self.assertRaises(GraphReadError) as raised:
            service.search_memory(
                SearchMemoryRequest(
                    self._global_session(),
                    GraphReadScope(ReadScopeKind.GLOBAL_CLI),
                    query="record_alpha",
                )
            )
        self.assertEqual(GraphReadErrorCategory.SCOPE_DENIED, raised.exception.category)

    def test_search_sanitizes_before_strict_character_budget_including_first_record(self) -> None:
        self._seed()

        def expanded(value: JsonObject) -> object:
            value["results"] = [{"record_id": "record_alpha", "summary": "X" * 500}]
            return value

        result = self._service(sanitizer=expanded).search_memory(
            SearchMemoryRequest(
                self._subscription_session(),
                GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                query="record_alpha",
                max_chars=100,
            )
        )
        self.assertEqual([], result.payload["results"])
        self.assertEqual(0, result.payload["result_count"])
        self.assertTrue(result.payload["truncated"])
        self.assertLessEqual(len(json.dumps(result.payload["results"], ensure_ascii=False)), 100)

    def test_owner_validation_and_context_share_a_snapshot(self) -> None:
        self._seed()
        service = self._service()
        request = RecallContextRequest(
            session=self._subscription_session(),
            scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
        )

        def write(writer: v4.KnowledgeGraphV4) -> None:
            writer.rebind_consumer(
                "consumer_alpha",
                task_id="task_alpha",
                expected_old_agent_id="agent_alpha",
                new_agent_id="agent_new",
            )
            applied(
                writer,
                [change("record_alpha", name="After revocation")],
                fingerprint="owner-after",
                expected_revisions={"record_alpha": 1},
            )

        original = v4.KnowledgeGraphV4.subscription_identity
        with scheduled_commit(self.store_path, write) as pause:

            def identity_then_pause(
                reader: v4.KnowledgeGraphV4, subscription_id: str
            ) -> dict[str, object] | None:
                identity = original(reader, subscription_id)
                pause()
                return identity

            with mock.patch.object(
                v4.KnowledgeGraphV4, "subscription_identity", new=identity_then_pause
            ):
                result = service.recall_context(request)

        self.assertEqual(result.payload["watermark"], 1)
        records = cast(list[dict[str, object]], result.payload["records"])
        self.assertEqual([record["revision"] for record in records], [1])
        with self.assertRaises(GraphReadError) as raised:
            service.recall_context(request)
        self.assertEqual(raised.exception.category, GraphReadErrorCategory.AUTHORITY_DENIED)

    def test_composition_classifier_maps_backend_failures_to_safe_public_categories(self) -> None:
        """The private service receives only classified failures, never storage imports."""

        def service_that_fails(error: Exception) -> GraphReadService:
            def fail_config() -> object:
                raise error

            return GraphReadService(
                GraphReadDependencies(
                    load_config=fail_config,
                    resolve_store_path=lambda _config: self.store_path,
                    validate_store_path=lambda _config, _path: None,
                    detect_store=lambda _path: "sqlite_v4",
                    inspect_store=lambda _path: {},
                    load_plan_key=lambda _config, _path: None,
                    open_store=_SingleStoreOpener(_WriteFailingReadStore()),
                    sanitize=lambda value: value,
                    classify_error=lambda caught: classify_graph_backend_error(caught, v4),
                )
            )

        cases = (
            (
                v4.PlanTokenError("private token"),
                GraphReadErrorCategory.INVALID_REQUEST,
                "Malformed signed token",
            ),
            (
                v4.StoreFormatError("private path"),
                GraphReadErrorCategory.UNHEALTHY_GRAPH,
                "graph is unhealthy",
            ),
            (
                v4.ValidationError("private SQL"),
                GraphReadErrorCategory.UNHEALTHY_GRAPH,
                "graph is unhealthy",
            ),
            (
                v4.PathSafetyError("private path"),
                GraphReadErrorCategory.UNAVAILABLE_CAPABILITY,
                "graph is unavailable",
            ),
            (
                OSError("/tmp/private-graph.sqlite"),
                GraphReadErrorCategory.UNAVAILABLE_CAPABILITY,
                "graph is unavailable",
            ),
            (
                v4.ConcurrencyConflict("private revision"),
                GraphReadErrorCategory.CONFLICT,
                "graph state changed; retry request",
            ),
            (
                v4.SubscriptionError("private subscription"),
                GraphReadErrorCategory.SCOPE_DENIED,
                "subscription scope is unavailable",
            ),
            (
                ValueError("malformed cursor secret"),
                GraphReadErrorCategory.INVALID_REQUEST,
                "cursor is invalid",
            ),
        )
        request = BrainStatusRequest(
            session=self._global_session(), scope=GraphReadScope(ReadScopeKind.GLOBAL_CLI)
        )
        for error, category, message in cases:
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(GraphReadError) as raised:
                    service_that_fails(error).brain_status(request)
                self.assertEqual(category, raised.exception.category)
                self.assertEqual(message, str(raised.exception))

    def _seed(self) -> None:
        with self.create_store() as store:
            applied(store, [change("record_alpha")], fingerprint="application-service")
            store.register_consumer("consumer_alpha", agent_id="agent_alpha", task_id="task_alpha")
            store.register_consumer("consumer_beta", agent_id="agent_beta", task_id="task_beta")
            store.subscribe(
                "consumer_alpha",
                {"record_ids": ["record_alpha"]},
                subscription_id="subscription_alpha",
                start_watermark=0,
            )
            store.subscribe(
                "consumer_beta",
                {"all": True},
                subscription_id="subscription_beta",
                start_watermark=0,
            )

    def _service(
        self,
        opener: OpenReadStore | None = None,
        *,
        sanitizer: ResultSanitizer | None = None,
        authority_mode: ReadAuthorityMode = ReadAuthorityMode.EXACT_SESSION,
        classifier: ErrorClassifier | None = None,
    ) -> GraphReadService:
        read_opener = opener or _ReadOnlyOpener(self.store_path)

        def identity_sanitizer(value: JsonObject) -> object:
            return value

        return GraphReadService(
            GraphReadDependencies(
                load_config=lambda: {"store": self.store_path, "plan_key": PLAN_KEY},
                resolve_store_path=lambda config: cast(Path, config["store"]),
                validate_store_path=lambda _config, _path: None,
                detect_store=lambda _path: "sqlite_v4",
                inspect_store=lambda _path: {
                    "safe": True,
                    "coordination_scope": "same-machine-only",
                },
                load_plan_key=lambda config, _path: cast(bytes, config["plan_key"]),
                open_store=read_opener,
                sanitize=sanitizer or identity_sanitizer,
                authority_mode=authority_mode,
                classify_error=classifier,
            )
        )

    @staticmethod
    def _global_session() -> GraphReadSession:
        return GraphReadSession(agent_id="cli", task_id="task", run_id="run", consumer_id=None)

    def test_subscription_backend_failures_keep_safe_categories_and_release_snapshot(self) -> None:
        """A failed lookup is not evidence that a subscription is unknown."""

        self._seed()
        cases = (
            (
                sqlite3.OperationalError("private SQL"),
                GraphReadErrorCategory.INTERNAL_ERROR,
                "graph request could not be completed",
            ),
            (
                v4.PathSafetyError("private path"),
                GraphReadErrorCategory.UNAVAILABLE_CAPABILITY,
                "graph is unavailable",
            ),
            (
                v4.StoreFormatError("private state"),
                GraphReadErrorCategory.UNHEALTHY_GRAPH,
                "graph is unhealthy",
            ),
            (
                ValueError("private identifier"),
                GraphReadErrorCategory.INVALID_REQUEST,
                "subscription ID is invalid",
            ),
        )
        scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha")
        with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as reader:
            service = self._service(
                _SingleStoreOpener(cast(GraphReadStore, reader)),
                classifier=lambda error: classify_graph_backend_error(error, v4),
            )
            before = reader.state()
            for operation in ("context", "inbox"):
                for error, category, message in cases:
                    with self.subTest(operation=operation, error=type(error).__name__):
                        with (
                            mock.patch.object(
                                v4.KnowledgeGraphV4, "subscription_identity", side_effect=error
                            ),
                            self.assertRaises(GraphReadError) as raised,
                        ):
                            if operation == "context":
                                service.recall_context(
                                    RecallContextRequest(self._subscription_session(), scope)
                                )
                            else:
                                service.pull_changes(
                                    PullChangesRequest(self._subscription_session(), scope)
                                )
                        self.assertEqual(raised.exception.category, category)
                        self.assertEqual(str(raised.exception), message)
                        self.assertFalse(reader.connection.in_transaction)
            self.assertEqual(reader.state(), before)

    def test_service_failure_releases_snapshot_and_next_call_is_fresh(self) -> None:
        self._seed()
        with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as reader:
            service = self._service(_SingleStoreOpener(cast(GraphReadStore, reader)))
            request = RecallContextRequest(
                session=self._subscription_session(),
                scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                max_items=0,
            )
            with self.assertRaises(GraphReadError):
                service.recall_context(request)
            self.assertFalse(reader.connection.in_transaction)
            with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as writer:
                applied(writer, [change("record_beta")], fingerprint="after-failure")
            result = service.recall_context(
                RecallContextRequest(
                    session=self._subscription_session(),
                    scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                )
            )
            self.assertEqual(result.payload["watermark"], 2)
            self.assertFalse(reader.connection.in_transaction)

    @staticmethod
    def _subscription_session() -> GraphReadSession:
        return GraphReadSession(
            agent_id="agent_alpha",
            task_id="task_alpha",
            run_id="untrusted-run-id",
            consumer_id="consumer_alpha",
        )

    def test_global_read_payloads_preserve_query_and_feed_semantics(self) -> None:
        """This fails if the service reshapes search/feed payloads or hides provenance."""

        self._seed()
        service = self._service()
        global_scope = GraphReadScope(ReadScopeKind.GLOBAL_CLI)
        recall = service.recall_context(
            RecallContextRequest(
                session=self._global_session(),
                scope=global_scope,
                query="record_alpha",
                limit=10,
                max_chars=50_000,
            )
        )
        changes = service.pull_changes(
            PullChangesRequest(
                session=self._global_session(),
                scope=global_scope,
                since_watermark=0,
                limit=10,
            )
        )

        with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as store:
            self.assertEqual(
                recall.payload,
                store.search("record_alpha", limit=10, collections=None),
            )
            self.assertEqual(
                changes.payload,
                store.mutation_feed(
                    0,
                    limit=10,
                    selector={
                        "all": True,
                        "entity_ids": [],
                        "record_ids": [],
                        "collections": [],
                        "discovery_kinds": [],
                    },
                ),
            )
        self.assertIn("producer", cast(list[dict[str, object]], changes.payload["changes"])[0])

    def test_subscription_reads_require_exact_consumer_owner_not_run_id(self) -> None:
        """This fails if a run ID or a capped status list becomes subscription authority."""

        self._seed()
        service = self._service()
        scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha")
        context = service.recall_context(
            RecallContextRequest(
                session=self._subscription_session(), scope=scope, max_items=10, max_chars=50_000
            )
        )
        inbox = service.pull_changes(
            PullChangesRequest(session=self._subscription_session(), scope=scope, limit=10)
        )

        self.assertEqual(context.operation, "recall_context")
        self.assertEqual(context.payload["subscription_id"], "subscription_alpha")
        self.assertEqual(inbox.payload["subscription_id"], "subscription_alpha")
        self.assertIn("ack_token", inbox.payload)

        mismatch = GraphReadSession(
            agent_id="agent_beta",
            task_id="task_beta",
            run_id="same-untrusted-run-id",
            consumer_id="consumer_alpha",
        )
        with self.assertRaises(GraphReadError) as raised:
            service.recall_context(RecallContextRequest(session=mismatch, scope=scope))
        self.assertEqual(raised.exception.category, GraphReadErrorCategory.AUTHORITY_DENIED)
        self.assertNotIn("agent_beta", str(raised.exception))

    def _busy_context(
        self, *, with_repeats: bool = False, shared_checks: bool = False, due: bool = False
    ) -> RecallContextRequest:
        refs = [{"target_id": "studio", "kind": "entity"}]
        with self.create_store() as store:
            applied(store, [change("studio"), change("other")], fingerprint="projects")
            fields_by_id = [
                ("choice", {}),
                ("stale", {"status": "superseded"}),
                ("tentative", {"authority_state": "candidate"}),
                ("inferred", {"source_tier": "assistant_inference"}),
                ("private", {"sensitive": True}),
                ("no_reason", {"rationale": "  "}),
                ("shared", {"entity_refs": ["studio", "other"]}),
            ]
            if with_repeats:
                fields_by_id.extend((f"batch_{i}", {"title": f"Paint batch {i}"}) for i in range(5))
            choices = []
            for key, fields in fields_by_id:
                item = change(key, collection="decisions", refs=refs)
                item["payload"].update(
                    title="Sliding doors",
                    rationale="Leave room for wheelchairs",
                    entity_refs=["studio"],
                    status="accepted",
                    authority_state="accepted",
                    source_tier="explicit_user_statement",
                )
                item["payload"].update(fields)
                if key == "choice" and not with_repeats:
                    # Normal capture can omit lifecycle even on an accepted decision.
                    del item["payload"]["lifecycle"]
                choices.append(item)
            applied(store, choices, fingerprint="choices")
            if due:
                applied(store, [self._loop(f"work_{i}") for i in range(6)], fingerprint="tasks")
            receipts = [
                change(f"check_{i:02}", collection="receipts", refs=refs) for i in range(15)
            ]
            for receipt in receipts:
                receipt["payload"].update(kind="verification", verified=True)
                del receipt["payload"]["lifecycle"]
            receipts[11]["payload"]["verified"] = False
            if shared_checks:
                # A receipt may have references in its payload, separately, or both.
                receipts[7]["payload"]["entity_refs"] = ["other"]
                receipts[8]["refs"] = [*refs, {"target_id": "other", "kind": "entity"}]
                receipts[9]["refs"] = [{"target_id": "studio", "kind": "related"}]
                receipts[10]["payload"]["entity_refs"] = ["studio", "other"]
            applied(store, receipts, fingerprint="checks")
            store.register_consumer("consumer_alpha", agent_id="agent_alpha", task_id="task_alpha")
            store.subscribe(
                "consumer_alpha", {"entity_ids": ["studio"]}, subscription_id="subscription_alpha"
            )
        return RecallContextRequest(
            self._subscription_session(),
            GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
            max_items=7 if with_repeats else 12,
            max_chars=12_000,
            plan_fingerprint="doors",
        )

    def _assert_signed_ids(self, view: JsonObject, ids: Sequence[object]) -> None:
        token = v4.verify_plan_token(str(view["plan_token"]), PLAN_KEY)
        read_set = token["read_set"]
        assert isinstance(read_set, list)
        self.assertCountEqual(ids, [row["record_id"] for row in read_set])

    def test_busy_context_keeps_recent_work_and_signs_the_older_choice(self) -> None:
        """Only confirmed, single-subject decisions can replace a successful check."""
        request = self._busy_context()
        with mock.patch.object(v4, "utc_now", return_value="2026-09-07T12:00:00+00:00"):
            reply = self._service().recall_context(request).payload
            rows = cast(list[dict[str, object]], reply["records"])
            ids = [str(row["record_id"]) for row in rows]
            self.assertEqual([f"check_{i:02}" for i in range(10)] + ["check_11", "choice"], ids)
            self.assertTrue(reply["truncated"])
            self.assertLessEqual(len(json.dumps(reply)), request.max_chars)
            self.assertEqual(
                sum(len(json.dumps(row["payload"], separators=(",", ":"))) for row in rows),
                reply["char_count"],
            )
            with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as store:
                self.assertEqual(
                    store.create_plan_token(ids, fingerprint="doors"), reply["plan_token"]
                )

    def test_subject_and_its_own_id_keep_the_same_choice_without_widening_scope(self) -> None:
        request = self._busy_context()
        scopes = {
            "own": {"entity_ids": ["studio"], "record_ids": ["studio"]},
            "named": {"entity_ids": ["studio"], "record_ids": ["studio", "check_10"]},
            "additional": {"entity_ids": ["studio"], "record_ids": ["other"]},
            "both": {"entity_ids": ["studio", "other"]},
        }
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            for name, selector in scopes.items():
                store.subscribe("consumer_alpha", selector, subscription_id=name)
        checks = [f"check_{i:02}" for i in range(12)]
        for name, selector in scopes.items():
            with self.subTest(name=name):
                scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, name)
                view = self._service().recall_context(replace(request, scope=scope)).payload
                saved = cast(JsonObject, view["selector"])
                for field, values in selector.items():
                    self.assertEqual(sorted(values), saved[field])
                ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
                expected = [*checks[:10], "check_11", "choice"] if name == "own" else checks
                self.assertEqual(expected, ids)
                self._assert_signed_ids(view, ids)

    def test_shared_or_uncertain_checks_stay_in_the_signed_context(self) -> None:
        request = self._busy_context(shared_checks=True)
        view = self._service().recall_context(request).payload
        ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
        checks = [f"check_{i:02}" for i in range(12)]
        self.assertEqual([*checks[:6], *checks[7:], "choice"], ids)
        self._assert_signed_ids(view, ids)

    @staticmethod
    def _loop(key: str, *, accepted: bool = True, future: bool = False) -> dict[str, object]:
        item = change(
            key, collection="open_loops", refs=[{"target_id": "studio", "kind": "entity"}]
        )
        item["payload"].update(
            authority_state="accepted" if accepted else "candidate",
            status="open",
            source_tier="explicit_user_statement" if accepted else "assistant_inference",
            checkpoint_at="2030-01-01T12:00:00Z" if future else "2026-01-01T12:00:00Z",
            next_action="Review the workshop door",
        )
        return item

    def _tight_reminder(
        self, request: RecallContextRequest, *, sanitizer: ResultSanitizer | None = None
    ) -> JsonObject:
        """Allow exactly enough for the fitted records with the reminder withheld."""
        with mock.patch.object(v4, "utc_now", return_value="2026-09-07T12:00:00Z"):
            service = self._service()
            full = service.recall_context(replace(request, max_chars=50_000)).payload
            rows = cast(list[JsonObject], full["records"])
            ids = [str(row["record_id"]) for row in rows]
            without = dict(full)
            without["overdue"] = dict(
                items=[], truncated=True, omitted=True, reason="budget_exhausted"
            )
            if request.plan_fingerprint:
                with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as store:
                    without["plan_token"] = store.create_plan_token(
                        ids, fingerprint=request.plan_fingerprint
                    )
            limit = len(json.dumps(without, ensure_ascii=False))
            view = (
                self._service(sanitizer=sanitizer)
                .recall_context(replace(request, max_chars=limit))
                .payload
            )
            self.assertLessEqual(len(json.dumps(view, ensure_ascii=False)), limit)
            return view

    def test_overdue_reminder_keeps_earlier_choice_and_signs_the_final_evidence(self) -> None:
        request = self._busy_context(due=True)
        view = self._tight_reminder(request)
        reminder = cast(JsonObject, view["overdue"])
        items = cast(list[JsonObject], reminder["items"])
        self.assertEqual([item["id"] for item in items], ["work_0"])
        self.assertTrue(reminder["truncated"])
        self.assertFalse(reminder["omitted"])
        self.assertEqual(items[0]["owner_refs"], [])
        self.assertEqual(items[0]["checkpoint_at"], "2026-01-01T12:00:00Z")
        ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
        self.assertEqual([f"check_{i:02}" for i in range(9)] + ["check_11", "choice"], ids)
        self._assert_signed_ids(view, [*ids, "work_0"])

    def test_recent_overdue_item_beyond_the_first_five_already_identifies_work(self) -> None:
        request = self._busy_context(due=True)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            applied(store, [self._loop("work_6")], fingerprint="recent")
            due = store.review_loops("subscription_alpha", accepted_only=True, limit=5)
            self.assertNotIn("work_6", str(due["items"]))
        view = self._tight_reminder(request)
        ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
        self.assertEqual(["work_6", *[f"check_{i:02}" for i in range(10)], "choice"], ids)
        self.assertTrue(cast(JsonObject, view["overdue"])["omitted"])
        self._assert_signed_ids(view, ids)

    def test_later_checkpoint_and_suggestion_do_not_stand_in_for_overdue_work(self) -> None:
        request = self._busy_context(due=True)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            recent = [self._loop("future", future=True), self._loop("idea", accepted=False)]
            applied(store, recent, fingerprint="other-loops")
        view = self._tight_reminder(replace(request, plan_fingerprint=None))
        records = cast(list[JsonObject], view["records"])
        ids = [row["record_id"] for row in records]
        self.assertEqual(["future", "idea", *[f"check_{i:02}" for i in range(8)], "choice"], ids)
        items = cast(list[JsonObject], cast(JsonObject, view["overdue"])["items"])
        self.assertEqual([item["id"] for item in items], ["work_0"])
        self.assertNotIn("plan_token", view)

    def test_no_fourth_exchange_or_replacement_of_selected_history(self) -> None:
        request = self._busy_context(with_repeats=True, due=True)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            store.subscribe(
                "consumer_alpha",
                {"entity_ids": ["studio"], "record_ids": ["check_10"]},
                subscription_id="explicit",
            )
        for scope in ("subscription_alpha", "explicit"):
            with self.subTest(scope=scope):
                view = self._tight_reminder(
                    replace(
                        request,
                        max_items=12,
                        scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, scope),
                    )
                )
                rows = cast(list[JsonObject], view["records"])
                self.assertEqual(len(rows), 12)
                self.assertEqual(
                    sum(row["collection"] == "decisions" for row in rows),
                    3 if scope == "subscription_alpha" else 0,
                )
                self.assertTrue(cast(JsonObject, view["overdue"])["omitted"])
                self._assert_signed_ids(view, [row["record_id"] for row in rows])

    def test_overdue_reminder_never_displaces_an_uncertain_or_shared_verification(self) -> None:
        request = self._busy_context(due=True, shared_checks=True)
        view = self._tight_reminder(request)
        ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
        checks = [f"check_{i:02}" for i in range(12)]
        self.assertEqual([*checks[:6], *checks[7:], "choice"], ids)
        self.assertTrue(cast(JsonObject, view["overdue"])["omitted"])
        self._assert_signed_ids(view, ids)

    def test_partial_or_coupled_disclosure_keeps_the_check_and_reports_the_omission(self) -> None:
        request = self._busy_context(due=True)

        def limited(value: JsonObject) -> JsonObject:
            rows = cast(list[JsonObject], value["records"])
            section = cast(JsonObject, value["overdue"])
            if section["items"] and any(r["record_id"] == "choice" for r in rows):
                return {**value, "overdue": {**section, "items": [{"id": "work_0"}]}}
            return value

        view = self._tight_reminder(request, sanitizer=limited)
        self.assertTrue(cast(JsonObject, view["overdue"])["omitted"])
        ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
        self.assertEqual([f"check_{i:02}" for i in range(10)] + ["check_11", "choice"], ids)
        self._assert_signed_ids(view, ids)

    def _reports(self, large: int, action: str) -> None:
        task = self._loop("estimate")
        cast(JsonObject, task["payload"])["next_action"] = action
        receipts = []
        for i in range(12):
            item = change(
                f"report_{i:02}",
                collection="receipts",
                refs=[{"target_id": "studio", "kind": "entity"}],
            )
            item["payload"].update(kind="verification", verified=True)
            if i == large:
                item["payload"]["summary"] = "All door clearances passed. " * 32
            receipts.append(item)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            applied(store, [task], fingerprint="estimate")
            applied(store, receipts, fingerprint="additional-checks")

    def test_first_reminder_can_replace_one_larger_check_without_losing_the_smaller(self) -> None:
        request = self._busy_context()
        action = "Check invoices " + " ".join(f"INV-{n}" for n in range(100))
        self._reports(9, action)
        view = self._tight_reminder(request)
        ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
        self.assertEqual([f"report_{i:02}" for i in range(9)] + ["report_10", "choice"], ids)
        self._assert_signed_ids(view, [*ids, "estimate"])
        reminders = cast(list[JsonObject], cast(JsonObject, view["overdue"])["items"])
        self.assertEqual(reminders[0]["next_action"], action)

    def test_use_space_freed_by_a_decision_before_giving_up_another_check(self) -> None:
        request = self._busy_context()
        self._reports(11, "Check invoices")
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            store.subscribe(
                "consumer_alpha",
                {"entity_ids": ["studio"], "record_ids": ["report_11"]},
                subscription_id="named_report",
            )
        # First fit the twelve checks with the long report explicitly selected.
        mixed = self._tight_reminder(
            replace(request, scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, "named_report"))
        )
        self.assertTrue(cast(JsonObject, mixed["overdue"])["omitted"])
        self.assertEqual(mixed["item_count"], 12)
        limit = len(json.dumps(mixed, ensure_ascii=False))
        with mock.patch.object(v4, "utc_now", return_value="2026-09-07T12:00:00Z"):
            view = self._service().recall_context(replace(request, max_chars=limit)).payload
        ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
        self.assertEqual([f"report_{i:02}" for i in range(11)] + ["choice"], ids)
        self._assert_signed_ids(view, [*ids, "estimate"])
        self.assertLessEqual(len(json.dumps(view, ensure_ascii=False)), limit)

    def test_oversize_first_reminder_leaves_all_fitted_checks_in_place(self) -> None:
        request = self._busy_context()
        self._reports(9, "Review the complete invoice register. " * 50)
        view = self._tight_reminder(request)
        ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
        self.assertEqual([f"report_{i:02}" for i in range(11)] + ["choice"], ids)
        self.assertTrue(cast(JsonObject, view["overdue"])["omitted"])
        self._assert_signed_ids(view, ids)

    def test_context_counts_distinct_current_decisions_before_the_limit(self) -> None:
        """A second link must not crowd the 128th eligible decision out of the ranking."""
        link = {"kind": "related", "target_id": "studio"}
        entity = {"kind": "entity", "target_id": "studio"}
        with self.create_store() as store:
            applied(store, [change("studio"), change("other")], fingerprint="projects")
            moved = change("moved", collection="decisions", refs=[link])
            moved["payload"]["entity_refs"] = ["studio"]
            applied(store, [moved], fingerprint="initial")
            choices = []
            for i in range(129):
                key = f"choice_{i:03}"
                item = change(key, collection="decisions", refs=[link] if i == 0 else None)
                item["payload"].update(
                    title="Routine" if i < 127 else key,
                    rationale="Approved by the owner",
                    entity_refs=["studio"],
                    status="accepted",
                    authority_state="accepted",
                    source_tier="explicit_user_statement",
                )
                choices.append(item)
            moved = change("moved", collection="decisions", expected_revision=1)
            moved["payload"].update(
                choices[-1]["payload"], id="moved", title="Moved", entity_refs=["other"]
            )
            prior = change("prior", collection="decisions")
            prior["payload"].update(choices[0]["payload"], id="prior", title="Earlier")
            applied(store, [prior], fingerprint="prior")
            applied(store, choices, fingerprint="horizon")
            applied(store, [moved], fingerprint="reassigned")
            links = store.connection.execute(
                "SELECT record_id,revision,target_record_id,ref_kind FROM revision_refs "
                "WHERE record_id IN ('choice_000','moved') ORDER BY record_id,revision,ref_kind"
            )
            self.assertEqual(
                [
                    ("choice_000", 1, "studio", "entity"),
                    ("choice_000", 1, "studio", "related"),
                    ("moved", 1, "studio", "entity"),
                    ("moved", 1, "studio", "related"),
                    ("moved", 2, "other", "entity"),
                ],
                [tuple(row) for row in links],
            )
            checks = [
                change(f"check_{i:02}", collection="receipts", refs=[entity]) for i in range(15)
            ]
            for check in checks:
                check["payload"].update(kind="verification", verified=True)
            applied(store, checks, fingerprint="checks")
            store.register_consumer("consumer_alpha", agent_id="agent_alpha", task_id="task_alpha")
            store.subscribe(
                "consumer_alpha", {"entity_ids": ["studio"]}, subscription_id="subscription_alpha"
            )
            self.assertTrue(store.validate(full=True)["valid"])
        request = RecallContextRequest(
            self._subscription_session(),
            GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
            max_items=12,
            max_chars=12_000,
            plan_fingerprint="cutoff",
        )
        view = self._service().recall_context(request).payload
        ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
        self.assertEqual(
            [f"check_{i:02}" for i in range(9)] + ["choice_000", "choice_001", "choice_127"], ids
        )
        self._assert_signed_ids(view, ids)

        self._add_historical_links()
        self._assert_dense_cutoffs()
        dense = self._service().recall_context(request).payload
        self.assertEqual(view["records"], dense["records"])
        self._assert_signed_ids(dense, ids)

    def _assert_dense_cutoffs(self) -> None:
        """Tied choices enter together when fitting removes the tail of the initial pack."""
        sub = "subscription_alpha"
        with v4.open_store(self.store_path, readonly=True) as store, store.read_snapshot():
            tie = store.get_record("choice_000")["watermark"]
            end = store.get_record("check_00")["watermark"]
            self.assertEqual(tie, store.get_record("choice_128")["watermark"])
            _, fixed = store.context_waiting(sub, oldest=end, packed_items=12, max_chars=12_000)
            self.assertCountEqual([f"choice_{i:03}" for i in range(128)], fixed or ())
            _, hints = store.context_waiting(sub, oldest=tie, packed_items=16, max_chars=12_000)
            self.assertIn("prior", hints or ())
            for cutoff, expected in (
                (tie, ["prior"]),
                (end, ["choice_000", "choice_001", "choice_127"]),
            ):
                with self.subTest(cutoff=cutoff):
                    _, decisions = store.context_decisions(
                        sub,
                        before=cutoff,
                        checks=["check_09", "check_10", "check_11"],
                        max_chars=12_000,
                        decision_ids=hints,
                    )
                    self.assertCountEqual(expected, [row["record_id"] for row in decisions])

    def _add_historical_links(self) -> None:
        """Make the project dense without changing which current records are in scope."""
        # Exercise the dense lookup without creating thousands of current records.
        links = [{"target_id": "studio", "kind": f"related_{i}"} for i in range(4097)]
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            for revision in (None, 1):
                choice = change(
                    "withdrawn",
                    collection="decisions",
                    expected_revision=revision,
                    refs=links if revision is None else None,
                )
                choice["payload"].update(
                    title="Other project",
                    status="accepted",
                    rationale="Historical references do not confer access.",
                    authority_state="accepted",
                    entity_refs=["studio"] if revision is None else ["other"],
                    source_tier="explicit_user_statement",
                )
                applied(store, [choice], fingerprint=f"withdrawn-{revision}")
            self.assertTrue(store.validate(full=True)["valid"])

    def test_dense_context_requires_decision_authority_on_the_current_revision(self) -> None:
        """Only a complete, current and scoped superset can narrow the final query."""
        request = self._busy_context(shared_checks=True)
        self._add_historical_links()
        with v4.open_store(self.store_path, readonly=True) as store, store.read_snapshot():
            summary, hints = store.context_waiting(
                "subscription_alpha",
                oldest=store.get_record("check_00")["watermark"],
                packed_items=12,
                max_chars=12_000,
            )
            self.assertEqual(store.waiting_summary("subscription_alpha"), summary)
            self.assertEqual(1, summary["proposals"]["undecided"])
            self.assertEqual(("choice",), hints)

        for fingerprint in (None, "doors"):
            with self.subTest(fingerprint=fingerprint):
                view = (
                    self._service()
                    .recall_context(replace(request, plan_fingerprint=fingerprint))
                    .payload
                )
                ids = [row["record_id"] for row in cast(list[JsonObject], view["records"])]
                self.assertEqual([f"check_{i:02}" for i in range(12) if i != 6] + ["choice"], ids)
                self.assertNotIn("withdrawn", str(view))
                if fingerprint:
                    self._assert_signed_ids(view, ids)
                else:
                    self.assertNotIn("plan_token", view)

    def test_context_ranks_distinct_choices_and_rechecks_the_disclosed_size(self) -> None:
        """Prefer a distinctive choice, then try a smaller one if the full reply overflows."""
        request = self._busy_context(with_repeats=True)

        def expand_choice(value: JsonObject) -> JsonObject:
            if any(
                row["record_id"] == "choice" for row in cast(list[JsonObject], value["records"])
            ):
                return {**value, "notice": "x" * request.max_chars}
            return value

        for count, sanitizer, last in (
            (7, None, "choice"),
            (7, expand_choice, "check_06"),
            (8, expand_choice, "batch_0"),
        ):
            with self.subTest(last=last):
                reply = (
                    self._service(sanitizer=sanitizer)
                    .recall_context(replace(request, max_items=count))
                    .payload
                )
                ids = [row["record_id"] for row in cast(list[JsonObject], reply["records"])]
                self.assertEqual([f"check_{i:02}" for i in range(count - 1)] + [last], ids)
                self.assertLessEqual(len(json.dumps(reply)), request.max_chars)

    def test_subscription_context_can_request_the_existing_read_only_plan_token(self) -> None:
        """This fails if the explicit plan option disappears or changes context records."""

        self._seed()
        service = self._service()
        scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha")
        # Exact signed-token parity requires both paths to share an issuance time.
        with mock.patch.object(v4, "utc_now", return_value="2026-09-07T12:00:00+00:00"):
            result = service.recall_context(
                RecallContextRequest(
                    session=self._subscription_session(),
                    scope=scope,
                    max_items=10,
                    max_chars=50_000,
                    plan_fingerprint="application-plan",
                )
            )
            with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as store:
                direct_context = store.context_pack(
                    "subscription_alpha", max_items=10, max_chars=50_000
                )
                direct_records = cast(list[dict[str, object]], direct_context["records"])
                expected_token = store.create_plan_token(
                    [str(record["record_id"]) for record in direct_records],
                    fingerprint="application-plan",
                )
        self.assertEqual(result.payload["records"], direct_context["records"])
        self.assertEqual(result.payload["plan_token"], expected_token)

    def test_subscription_identity_is_an_exact_active_read_not_status_projection(self) -> None:
        """This fails if authority falls back to ``active_subscriptions`` pagination."""

        self._seed()
        with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as store:
            identity = store.subscription_identity("subscription_alpha")
        self.assertEqual(
            identity,
            {
                "subscription_id": "subscription_alpha",
                "consumer_id": "consumer_alpha",
                "agent_id": "agent_alpha",
                "task_id": "task_alpha",
                "active": True,
            },
        )

    def test_subscription_context_rejects_cli_budget_overflows(self) -> None:
        """This fails if service requests silently bypass established CLI caps."""

        self._seed()
        service = self._service()
        scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha")
        with self.assertRaises(GraphReadError) as items_error:
            service.recall_context(
                RecallContextRequest(
                    session=self._subscription_session(), scope=scope, max_items=501
                )
            )
        self.assertEqual(items_error.exception.category, GraphReadErrorCategory.INVALID_REQUEST)
        with self.assertRaises(GraphReadError) as chars_error:
            service.recall_context(
                RecallContextRequest(
                    session=self._subscription_session(), scope=scope, max_chars=100_001
                )
            )
        self.assertEqual(chars_error.exception.category, GraphReadErrorCategory.INVALID_REQUEST)

    def test_brain_status_rejects_subscription_scope_before_consumer_lookup(self) -> None:
        """This fails if a subscription caller can inspect another consumer's state."""

        self._seed()
        opener = _ReadOnlyOpener(self.store_path)
        service = self._service(opener)
        with self.assertRaises(GraphReadError) as raised:
            service.brain_status(
                BrainStatusRequest(
                    session=self._subscription_session(),
                    scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                    consumer_id="consumer_beta",
                )
            )
        self.assertEqual(raised.exception.category, GraphReadErrorCategory.SCOPE_DENIED)
        self.assertEqual(opener.calls, [])

    def test_invalid_runtime_scope_kinds_fail_before_any_global_read(self) -> None:
        """This fails if a string or object happens to fall through to global access."""

        self._seed()
        opener = _ReadOnlyOpener(self.store_path)
        service = self._service(opener)
        for invalid_kind in ("global_cli", object()):
            with self.subTest(invalid_kind=type(invalid_kind).__name__):
                with self.assertRaises(GraphReadError) as raised:
                    service.recall_context(
                        RecallContextRequest(
                            session=self._global_session(),
                            scope=GraphReadScope(cast(ReadScopeKind, invalid_kind)),
                            query="record_alpha",
                        )
                    )
                self.assertEqual(raised.exception.category, GraphReadErrorCategory.INVALID_REQUEST)
        self.assertEqual(opener.calls, [])

    def test_invalid_or_missing_subscription_scope_has_safe_deterministic_category(self) -> None:
        """This fails if identity lookup errors leak as internal failures."""

        self._seed()
        service = self._service()
        for subscription_id, category in (
            ("subscription_missing", GraphReadErrorCategory.SCOPE_DENIED),
            (" ", GraphReadErrorCategory.INVALID_REQUEST),
        ):
            with self.subTest(subscription_id=subscription_id):
                with self.assertRaises(GraphReadError) as raised:
                    service.pull_changes(
                        PullChangesRequest(
                            session=self._subscription_session(),
                            scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, subscription_id),
                        )
                    )
                self.assertEqual(raised.exception.category, category)
                if subscription_id.strip():
                    self.assertNotIn(subscription_id.strip(), str(raised.exception))

    def test_inactive_subscription_scope_is_denied_without_backend_detail(self) -> None:
        """This fails if a retired subscription is reported as an internal service fault."""

        self._seed()
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            store.connection.execute(
                "UPDATE subscriptions SET active=0 WHERE subscription_id=?",
                ("subscription_alpha",),
            )
            store.connection.commit()
        with self.assertRaises(GraphReadError) as raised:
            self._service().pull_changes(
                PullChangesRequest(
                    session=self._subscription_session(),
                    scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                )
            )
        self.assertEqual(raised.exception.category, GraphReadErrorCategory.SCOPE_DENIED)
        self.assertNotIn("subscription_alpha", str(raised.exception))
        with self.assertRaises(GraphReadError) as raised:
            self._service().search_memory(
                SearchMemoryRequest(
                    self._subscription_session(),
                    GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                    query="record_alpha",
                )
            )
        self.assertEqual(raised.exception.category, GraphReadErrorCategory.SCOPE_DENIED)

    def test_trusted_local_cli_mode_is_explicit_and_does_not_relax_default_session_mode(
        self,
    ) -> None:
        """This fails if local CLI compatibility silently weakens MCP/session authority."""

        self._seed()
        scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha")
        local_session = GraphReadSession(agent_id=None, task_id=None, run_id=None, consumer_id=None)
        with self.assertRaises(GraphReadError) as strict_error:
            self._service().recall_context(RecallContextRequest(session=local_session, scope=scope))
        self.assertEqual(strict_error.exception.category, GraphReadErrorCategory.AUTHORITY_DENIED)
        trusted = self._service(authority_mode=ReadAuthorityMode.TRUSTED_LOCAL_CLI)
        result = trusted.pull_changes(
            PullChangesRequest(session=local_session, scope=scope, limit=10)
        )
        self.assertEqual(result.payload["subscription_id"], "subscription_alpha")

    def test_global_recall_rejects_context_budget_overflow(self) -> None:
        """This fails if global recall accepts a larger character budget than the CLI."""

        self._seed()
        with self.assertRaises(GraphReadError) as raised:
            self._service().recall_context(
                RecallContextRequest(
                    session=self._global_session(),
                    scope=GraphReadScope(ReadScopeKind.GLOBAL_CLI),
                    query="record_alpha",
                    max_chars=100_001,
                )
            )
        self.assertEqual(raised.exception.category, GraphReadErrorCategory.INVALID_REQUEST)

    def test_change_cursor_is_bounded_and_typed_before_store_access(self) -> None:
        """This fails if malformed cursors become an unredacted backend failure."""

        self._seed()
        opener = _ReadOnlyOpener(self.store_path)
        service = self._service(opener)
        global_scope = GraphReadScope(ReadScopeKind.GLOBAL_CLI)
        for cursor in (cast(str, object()), "x" * 16_385):
            with self.subTest(cursor_type=type(cursor).__name__):
                with self.assertRaises(GraphReadError) as raised:
                    service.pull_changes(
                        PullChangesRequest(
                            session=self._global_session(),
                            scope=global_scope,
                            cursor=cursor,
                        )
                    )
                self.assertEqual(raised.exception.category, GraphReadErrorCategory.INVALID_REQUEST)
        self.assertEqual(opener.calls, [])

    def test_scope_validation_and_read_only_opening_leave_graph_unchanged(self) -> None:
        """This fails if an unscoped read is accepted or a read path writes/acknowledges."""

        self._seed()
        opener = _ReadOnlyOpener(self.store_path)
        service = self._service(opener)
        before_bytes = self.store_path.read_bytes()
        with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as store:
            before_state = store.state()
            before_consumer = store.consumer_status("consumer_alpha")

        with self.assertRaises(GraphReadError) as missing_scope:
            service.pull_changes(
                PullChangesRequest(
                    session=self._subscription_session(),
                    scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION),
                )
            )
        self.assertEqual(missing_scope.exception.category, GraphReadErrorCategory.INVALID_REQUEST)

        with self.assertRaises(GraphReadError) as coupled_global:
            service.brain_status(
                BrainStatusRequest(
                    session=self._subscription_session(),
                    scope=GraphReadScope(ReadScopeKind.GLOBAL_CLI),
                )
            )
        self.assertEqual(coupled_global.exception.category, GraphReadErrorCategory.SCOPE_DENIED)

        result = service.pull_changes(
            PullChangesRequest(
                session=self._subscription_session(),
                scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha"),
                limit=10,
            )
        )
        self.assertIn("ack_token", result.payload)
        self.assertEqual(self.store_path.read_bytes(), before_bytes)
        self.assertTrue(opener.calls)
        self.assertTrue(all(readonly for _, readonly, _ in opener.calls))
        with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as store:
            self.assertEqual(store.state(), before_state)
            self.assertEqual(store.consumer_status("consumer_alpha"), before_consumer)

    def test_every_service_operation_preserves_database_key_and_cursor_state(self) -> None:
        """This fails if any nominal read mutates durable graph or key material."""

        self._seed()
        config_path = self.root / "disposable-config.json"
        config_path.write_bytes(b'{"fixture":true}\n')

        def snapshot() -> tuple[object, ...]:
            key_path = v4._key_path(self.store_path)
            key_bytes = key_path.read_bytes() if key_path.exists() else None
            key_size = key_path.stat().st_size if key_path.exists() else None
            with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as store:
                return (
                    self.store_path.read_bytes(),
                    self.store_path.stat().st_size,
                    key_bytes,
                    key_size,
                    config_path.read_bytes(),
                    config_path.stat().st_size,
                    store.state(),
                    store.consumer_status("consumer_alpha"),
                    store.subscription_identity("subscription_alpha"),
                    store.connection.execute("SELECT COUNT(*) FROM mutations").fetchone()[0],
                    store.connection.execute("SELECT COUNT(*) FROM records").fetchone()[0],
                    store.connection.execute(
                        "SELECT last_ack_watermark FROM subscriptions WHERE subscription_id=?",
                        ("subscription_alpha",),
                    ).fetchone()[0],
                )

        service = self._service()
        before = snapshot()
        global_scope = GraphReadScope(ReadScopeKind.GLOBAL_CLI)
        subscription_scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha")
        service.brain_status(BrainStatusRequest(session=self._global_session(), scope=global_scope))
        service.recall_context(
            RecallContextRequest(
                session=self._global_session(), scope=global_scope, query="record_alpha"
            )
        )
        service.pull_changes(
            PullChangesRequest(session=self._global_session(), scope=global_scope, limit=1)
        )
        service.recall_context(
            RecallContextRequest(session=self._subscription_session(), scope=subscription_scope)
        )
        service.pull_changes(
            PullChangesRequest(
                session=self._subscription_session(), scope=subscription_scope, limit=1
            )
        )
        service.search_memory(
            SearchMemoryRequest(
                self._subscription_session(), subscription_scope, query="record_alpha"
            )
        )
        self.assertEqual(snapshot(), before)
        self.assertEqual(os.stat(config_path).st_size, len(b'{"fixture":true}\n'))

    def test_all_operations_use_only_read_methods_on_a_write_failing_store(self) -> None:
        """This fails if a read route starts an acknowledgement or other durable write."""

        store = _WriteFailingReadStore()
        opener = _SingleStoreOpener(store)

        service = GraphReadService(
            GraphReadDependencies(
                load_config=lambda: object(),
                resolve_store_path=lambda _config: self.store_path,
                validate_store_path=lambda _config, _path: None,
                detect_store=lambda _path: "sqlite_v4",
                inspect_store=lambda _path: {
                    "safe": True,
                    "coordination_scope": "same-machine-only",
                },
                load_plan_key=lambda _config, _path: None,
                open_store=opener,
                sanitize=lambda value: value,
            )
        )
        global_scope = GraphReadScope(ReadScopeKind.GLOBAL_CLI)
        subscription_scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, "subscription_alpha")
        service.brain_status(BrainStatusRequest(session=self._global_session(), scope=global_scope))
        service.recall_context(
            RecallContextRequest(session=self._global_session(), scope=global_scope, query="query")
        )
        service.pull_changes(PullChangesRequest(session=self._global_session(), scope=global_scope))
        service.recall_context(
            RecallContextRequest(session=self._subscription_session(), scope=subscription_scope)
        )
        service.pull_changes(
            PullChangesRequest(session=self._subscription_session(), scope=subscription_scope)
        )
        service.review_queue(
            ReviewQueueRequest(session=self._subscription_session(), scope=subscription_scope)
        )
        service.fold_candidates(
            FoldCandidatesRequest(session=self._subscription_session(), scope=subscription_scope)
        )
        service.review_answers(
            ReviewAnswersRequest(
                session=self._subscription_session(),
                scope=subscription_scope,
                document=AnswersDocument(
                    observed_at="2026-01-20T09:30:00+00:00",
                    title="Synthetic answers",
                    answers=(Answer(record_id="decision_idea", answer="accept"),),
                ),
            )
        )
        self.assertEqual(
            store.read_calls,
            [
                "state",
                "search",
                "mutation_feed",
                "subscription_identity",
                "context_pack",
                "review_loops",
                "preferences",
                "current_state",
                "waiting_summary",
                "subscription_identity",
                "inbox",
                "subscription_identity",
                "review_queue",
                "subscription_identity",
                "fold_candidates",
                "subscription_identity",
                "scoped_records",
            ],
        )
        self.assertTrue(all(readonly for _, readonly, _ in opener.calls))

    def test_brain_status_excludes_records_and_sanitizes_complete_payload(self) -> None:
        """This fails if status leaks records or skips the injected disclosure boundary."""

        self._seed()
        service = self._service(sanitizer=lambda value: {"safe": value["graph"]["watermark"]})
        result = service.brain_status(
            BrainStatusRequest(
                session=self._global_session(),
                scope=GraphReadScope(ReadScopeKind.GLOBAL_CLI),
                consumer_id="consumer_alpha",
            )
        )
        self.assertEqual(result.payload, {"safe": 1})
        self.assertNotIn("records", result.payload)

    def test_brain_status_projects_store_health_without_diagnostics(self) -> None:
        """This fails if a public health result passes through store diagnostics."""

        for path in PATH_CASES:
            with self.subTest(path=path):
                assessment = {
                    "path": path,
                    "filesystem_type": "syntheticfs",
                    "safe": True,
                    "reasons": [f"diagnostic inspected {path}"],
                    "diagnostics": {"path": path, "nested": {"path": path}},
                    "unexpected": "do not expose",
                    "coordination_scope": "same-machine-only",
                }
                service = GraphReadService(
                    GraphReadDependencies(
                        load_config=lambda: object(),
                        resolve_store_path=lambda _config: self.store_path,
                        validate_store_path=lambda _config, _path: None,
                        detect_store=lambda _path: "sqlite_v4",
                        inspect_store=lambda _path, assessment=assessment: assessment,
                        load_plan_key=lambda _config, _path: None,
                        open_store=_SingleStoreOpener(_WriteFailingReadStore()),
                        sanitize=lambda value: value,
                    )
                )

                result = service.brain_status(
                    BrainStatusRequest(
                        session=self._global_session(),
                        scope=GraphReadScope(ReadScopeKind.GLOBAL_CLI),
                    )
                )

                self.assertEqual(
                    result.payload["store"],
                    {"safe": True, "coordination_scope": "same-machine-only"},
                )
                self.assertNotIn("Support/tedd", json.dumps(result.payload))
                self.assertNotIn("client-brain", json.dumps(result.payload))

    def test_brain_status_rejects_malformed_store_health(self) -> None:
        """This fails if missing or malformed health fields reach public output."""

        cases = (
            (
                "truthy safe string",
                {"safe": "true", "coordination_scope": "same-machine-only"},
            ),
            ("missing safe", {"coordination_scope": "same-machine-only"}),
            (
                "numeric safe",
                {"safe": 1, "coordination_scope": "same-machine-only"},
            ),
            ("missing coordination scope", {"safe": True}),
            (
                "incorrect coordination scope",
                {"safe": True, "coordination_scope": "multi-machine"},
            ),
        )

        for label, assessment in cases:
            with self.subTest(label=label):
                service = GraphReadService(
                    GraphReadDependencies(
                        load_config=lambda: object(),
                        resolve_store_path=lambda _config: self.store_path,
                        validate_store_path=lambda _config, _path: None,
                        detect_store=lambda _path: "sqlite_v4",
                        inspect_store=lambda _path, assessment=assessment: assessment,
                        load_plan_key=lambda _config, _path: None,
                        open_store=_SingleStoreOpener(_WriteFailingReadStore()),
                        sanitize=lambda value: value,
                    )
                )

                with self.assertRaises(GraphReadError) as raised:
                    service.brain_status(
                        BrainStatusRequest(
                            session=self._global_session(),
                            scope=GraphReadScope(ReadScopeKind.GLOBAL_CLI),
                        )
                    )

                self.assertEqual(GraphReadErrorCategory.INVALID_REQUEST, raised.exception.category)

    def test_brain_status_preserves_a_valid_unsafe_health_boolean(self) -> None:
        """This fails if the public projection changes a verified unsafe result."""

        service = GraphReadService(
            GraphReadDependencies(
                load_config=lambda: object(),
                resolve_store_path=lambda _config: self.store_path,
                validate_store_path=lambda _config, _path: None,
                detect_store=lambda _path: "sqlite_v4",
                inspect_store=lambda _path: {
                    "safe": False,
                    "coordination_scope": "same-machine-only",
                },
                load_plan_key=lambda _config, _path: None,
                open_store=_SingleStoreOpener(_WriteFailingReadStore()),
                sanitize=lambda value: value,
            )
        )

        result = service.brain_status(
            BrainStatusRequest(
                session=self._global_session(),
                scope=GraphReadScope(ReadScopeKind.GLOBAL_CLI),
            )
        )

        self.assertEqual(
            {"safe": False, "coordination_scope": "same-machine-only"}, result.payload["store"]
        )

    def test_brain_status_hides_health_when_the_store_is_unavailable(self) -> None:
        """This fails if a non-v4 store exposes any diagnostic health assessment."""

        service = GraphReadService(
            GraphReadDependencies(
                load_config=lambda: object(),
                resolve_store_path=lambda _config: self.store_path,
                validate_store_path=lambda _config, _path: None,
                detect_store=lambda _path: "missing",
                inspect_store=lambda _path: self.fail("unavailable stores must not be inspected"),
                load_plan_key=lambda _config, _path: None,
                open_store=_SingleStoreOpener(_WriteFailingReadStore()),
                sanitize=lambda value: value,
            )
        )

        with self.assertRaises(GraphReadError) as raised:
            service.brain_status(
                BrainStatusRequest(
                    session=self._global_session(),
                    scope=GraphReadScope(ReadScopeKind.GLOBAL_CLI),
                )
            )

        self.assertEqual(GraphReadErrorCategory.UNAVAILABLE_CAPABILITY, raised.exception.category)
        self.assertEqual("graph is unavailable", str(raised.exception))


if __name__ == "__main__":
    import unittest

    unittest.main()

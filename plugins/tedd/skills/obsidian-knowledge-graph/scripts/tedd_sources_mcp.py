#!/usr/bin/env python3
"""Explicit source endpoint. Requires reviewed Codex begin/end lifecycle hooks.

This entry point does not install hooks, enable capture, or change graph policy.
Optional --google-client and --google-account configure the separate Google API
route. --google-client is a desktop app configuration, not a connector token.
Optional --google-credentials enables explicitly approved OS-protected reuse.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, closing, contextmanager
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import cast

from tedd_knowledge_graph import CapturePacketError
from tedd_knowledge_graph.source_authority import AccessDecision, authorized_scope
from tedd_knowledge_graph.source_bind_memory import bind_memory_flags
from tedd_knowledge_graph.source_contracts import (
    MANIFEST_BYTES,
    SourceArchiveError,
    SourceExcerpt,
    SourceMetadata,
    SourceRef,
    SourceScope,
    encode,
    parse_json,
)
from tedd_knowledge_graph.source_credentials import CredentialStore
from tedd_knowledge_graph.source_google import GoogleSourceSession
from tedd_knowledge_graph.source_host import SourceHost
from tedd_knowledge_graph.source_intake import IntakeFileRequest, IntakeHelpers
from tedd_knowledge_graph.source_mcp import SOURCE_COMMANDS, SourceMcpServer, SourceTurn
from tedd_knowledge_graph.source_read_requests import (
    CaptureGoogleRequest,
    CheckMemoryRequest,
    ImportExportsRequest,
    InspectRequest,
    ListGoogleRequest,
    LookupRequest,
    OwnerViewRequest,
    RenderDocumentRequest,
    RenderImageRequest,
    ScopedSourceRequest,
    SourceReadRequest,
)
from tedd_knowledge_graph.source_reader_cold import load_mac_cold_entitlement
from tedd_knowledge_graph.source_reader_contracts import SourceReader
from tedd_knowledge_graph.source_reader_host import ReaderCoordinator
from tedd_knowledge_graph.source_reader_runtime import load_mac_runtime_binding
from tedd_knowledge_graph.source_review import ReviewRendering, SourceProgress
from tedd_knowledge_graph.v4_application_contracts import (
    GraphReadScope,
    GraphReadSession,
    JsonObject,
    ReadScopeKind,
)
from tedd_knowledge_graph.v4_mcp_contracts import MAX_RESPONSE_BYTES
from tedd_knowledge_graph.v4_mcp_stdio import serve, stdio_streams

CommandRequest = (
    argparse.Namespace
    | IntakeFileRequest
    | CaptureGoogleRequest
    | ImportExportsRequest
    | SourceReadRequest
    | ListGoogleRequest
    | OwnerViewRequest
)


def load_mac_reader(path: Path) -> ReaderCoordinator:
    """Build the source reader from one already-enrolled private runtime."""

    binding = load_mac_runtime_binding(path)
    return ReaderCoordinator(binding.runtime, binding=binding)


def load_mac_cold_reader(path: Path) -> ReaderCoordinator:
    """Build the source reader from one reviewed cold entitlement."""

    cold = load_mac_cold_entitlement(path)
    return ReaderCoordinator(cold.runtime, cold=cold, profile_owners=cold.profile_authority())


class SourceOperations:
    """Host-configured source command adapter for the selected Google account and local readers.

    Source commands share one worker slot. Google connection controls use another.
    The adapter caches one Google session for selected files or linked folders.
    Replacing it discards its in-memory bearer and selections.
    No provider request or interactive consent runs inside a publication lock.
    """

    def __init__(
        self,
        config: Path,
        client: Path | None = None,
        account: str | None = None,
        *,
        reader_python: Path | None = None,
        renderer: Path | None = None,
        svg_renderer: Path | None = None,
        svg_font: Path | None = None,
        av1_validator: Path | None = None,
        office_converter: Path | None = None,
        office_work_root: Path | None = None,
        credentials: CredentialStore | None = None,
        browser_export_root: Path | None = None,
        reader: SourceReader | None = None,
    ) -> None:
        """Bind host-selected source readers, viewers and Google access settings.

        Google access requires the client and account together. Saved credentials
        require that pair. SVG requires its renderer, font and reader interpreter.
        AV1 validation also requires the interpreter. Office conversion requires its
        converter, work root, reader interpreter and page renderer. A browser export
        root requires an absolute path and either a reader or a reader interpreter.

        Raises:
            SourceArchiveError: ``capability_unavailable`` for an incomplete combination.
        """
        if (client is None) != (account is None) or (credentials is not None and client is None):
            raise SourceArchiveError("capability_unavailable")
        self._config, self._client, self._account = config, client, account
        self._reader = reader
        self._reader_python, self._renderer = reader_python, renderer
        if (svg_renderer is None) != (svg_font is None) or (
            svg_renderer is not None and reader_python is None
        ):
            raise SourceArchiveError("capability_unavailable")
        if av1_validator is not None and reader_python is None:
            raise SourceArchiveError("capability_unavailable")
        self._image_reader = IntakeHelpers(
            reader_python=_path_argument(reader_python),
            svg_renderer=_path_argument(svg_renderer),
            svg_font=_path_argument(svg_font),
            av1_validator=_path_argument(av1_validator),
        )
        if (office_converter is None) != (office_work_root is None) or (
            office_converter is not None and (reader_python is None or renderer is None)
        ):
            raise SourceArchiveError("capability_unavailable")
        self._office_converter, self._office_work_root = office_converter, office_work_root
        self._google: GoogleSourceSession | None = None
        self._credentials = credentials
        self._google_turn: SourceTurn | None = None
        if browser_export_root is not None and (
            not browser_export_root.is_absolute() or (reader_python is None and reader is None)
        ):
            raise SourceArchiveError("capability_unavailable")
        self._browser_export_root = browser_export_root

    def close(self) -> None:
        """Discard the in-memory Google bearer and selections and forget their source turn."""
        if self._google is not None:
            self._google.disconnect()
            self._google = None
        self._google_turn = None

    def _credential_root(self) -> CredentialStore:
        """Reuse one privacy check for sign-in and connection-level controls."""
        import tedd_sources

        credentials = self._credentials
        if credentials is None:
            raise SourceArchiveError("capability_unavailable")
        _, config = tedd_sources.load_config(self._config)
        store_path = tedd_sources.graph.secure_state_path(
            config.get("store_path"), "Canonical store"
        )
        root = tedd_sources.archive_path(str(credentials.root), store_path, config)
        if config.get("source_archive_root") is not None:
            archive = tedd_sources.archive_path(
                config.get("source_archive_root"), store_path, config
            )
            if tedd_sources._paths_overlap(root, archive):
                raise SourceArchiveError("privacy_rejected")
        return credentials

    def control(self, action: str, operation_id: str, turn: SourceTurn) -> JsonObject:
        """Disconnect the configured Google account or prepare it for fresh sign-in.

        A new disconnect or a recovery uses a private owner confirmation window.
        Disconnect may remove saved credentials and attempt provider revocation.
        When local access is reported disabled, discard the cached source session.
        Return the connection operation's report, including cancellation or a prior
        disconnect outcome for reconciliation.

        Raises:
            SourceArchiveError: ``capability_unavailable`` without a configured client,
                account and credential store, or for an unknown action.
        """
        from tedd_knowledge_graph import source_files, source_google_oauth
        from tedd_knowledge_graph.source_google_connection import GoogleConnection
        from tedd_knowledge_graph.source_google_control import disconnect_google, reconnect_google
        from tedd_knowledge_graph.source_viewer import PrivateViewer

        if (
            self._client is None
            or self._account is None
            or action not in {"disconnect_google", "reconnect_google"}
        ):
            raise SourceArchiveError("capability_unavailable")
        client = source_google_oauth.decode_client(
            parse_json(source_files.read_bytes(self._client, 65536))
        )
        connection = GoogleConnection(
            self._credential_root(), source_google_oauth.credential_key(client, self._account)
        )

        def confirm(description: str, purpose: str) -> bool:
            """Ask the owner to approve the named connection action in a private viewer."""
            with closing(PrivateViewer(confirmation=True)) as viewer:
                return viewer.confirm(description, turn.cancelled, action=purpose)

        if action == "disconnect_google":
            result = disconnect_google(
                connection, self._account, client.client_id, operation_id, turn.cancelled, confirm
            )
            if result.get("local_access_disabled") is True:
                self.close()
            return result
        return reconnect_google(
            connection, self._account, client.client_id, turn.cancelled, confirm
        )

    def _intake_request(
        self, arguments: list[str] | JsonObject, turn: SourceTurn
    ) -> IntakeFileRequest:
        """Build a host-owned intake request and check the input against the turn selection.

        The turn may permit use of the file while excluding retention. Capture checks
        that decision again before retaining it.

        Raises:
            SourceArchiveError: ``capability_unavailable`` for a document page without a
                reader or converter, or ``scope_denied`` for an unselected path.
        """
        from tedd_sources import intake_file_request

        if isinstance(arguments, dict):
            request = IntakeFileRequest.from_named(
                self._config, arguments, host_helpers=self._image_reader
            )
        else:
            request = intake_file_request(
                self._parse("intake-file", arguments), host_helpers=self._image_reader
            )
        if request.document_page is not None:
            self._require_document_reader()
            request = replace(
                request,
                helpers=replace(
                    self._image_reader,
                    renderer=_path_argument(self._renderer),
                    office_converter=_path_argument(self._office_converter),
                    office_work_root=_path_argument(self._office_work_root),
                ),
            )
        turn.authorize_local(request.input)
        return request

    def _parse(self, command: str, argv: list[str]) -> argparse.Namespace:
        """Parse an allowed source command with the host configuration.

        Raises:
            SourceArchiveError: ``capability_unavailable`` for unsupported commands or help
                flags, or ``invalid_request`` for rejected CLI arguments.
        """
        import tedd_sources

        if command not in SOURCE_COMMANDS or any(arg in {"--help", "-h"} for arg in argv):
            raise SourceArchiveError("capability_unavailable")
        command_parser = (
            tedd_sources.graph.build_parser()
            if command in {"capture", "source-evidence"}
            else tedd_sources.parser()
        )
        try:
            return command_parser.parse_args(["--config", str(self._config), command, *argv])
        except tedd_sources.graph.CLIArgumentError as error:
            raise SourceArchiveError("invalid_request") from error

    def _require_document_reader(self) -> None:
        """Raise ``capability_unavailable`` unless the host has a reader or Office converter."""
        if self._reader is None and self._office_converter is None:
            raise SourceArchiveError("capability_unavailable")

    def _render_document_request(self, arguments: list[str] | JsonObject) -> RenderDocumentRequest:
        """Bind a page request to the host's Office helpers.

        Named helper fields raise ``invalid_request``. With argv, caller-supplied
        helper paths raise ``scope_denied``. If the host lacks a reader or converter,
        ``capability_unavailable`` takes precedence over renderer or interpreter overrides.
        """
        request = (
            RenderDocumentRequest.from_named(self._config, arguments)
            if isinstance(arguments, dict)
            else RenderDocumentRequest.from_cli(self._parse("render-document", arguments))
        )
        helpers = request.helpers
        if helpers.office_converter is not None or helpers.office_work_root is not None:
            raise SourceArchiveError("scope_denied")
        self._require_document_reader()
        if helpers.renderer is not None or helpers.reader_python is not None:
            raise SourceArchiveError("scope_denied")
        return replace(
            request,
            helpers=IntakeHelpers(
                reader_python=_path_argument(self._reader_python),
                renderer=_path_argument(self._renderer),
                office_converter=_path_argument(self._office_converter),
                office_work_root=_path_argument(self._office_work_root),
            ),
        )

    def _import_exports_request(self, arguments: list[str] | JsonObject) -> ImportExportsRequest:
        """Bind the host reader. A caller-selected reader in argv raises ``scope_denied``."""
        if isinstance(arguments, dict):
            request = ImportExportsRequest.from_named(self._config, arguments)
        else:
            request = ImportExportsRequest.from_cli(self._parse("import-exports", arguments))
            if request.reader_python is not None:
                raise SourceArchiveError("scope_denied")
        return replace(request, reader_python=_path_argument(self._reader_python))

    def _owner_view_request(self, arguments: list[str] | JsonObject) -> OwnerViewRequest:
        """Reject caller-selected helpers and bind the host helpers for the selected view."""
        request = (
            OwnerViewRequest.from_named(self._config, arguments)
            if isinstance(arguments, dict)
            else OwnerViewRequest.from_cli(self._parse("owner-view", arguments))
        )
        supplied = request.helpers
        if any(
            value is not None
            for value in (
                supplied.svg_renderer,
                supplied.svg_font,
                supplied.av1_validator,
                supplied.office_converter,
                supplied.office_work_root,
            )
        ):
            raise SourceArchiveError("scope_denied")
        office = request.document_page is not None
        if office:
            self._require_document_reader()
        if supplied.reader_python is not None or supplied.renderer is not None:
            raise SourceArchiveError("scope_denied")
        page = request.page is not None or office
        needs_reader = page or request.image
        if self._reader is None and (
            (needs_reader and self._reader_python is None) or (page and self._renderer is None)
        ):
            raise SourceArchiveError("capability_unavailable")
        return replace(
            request,
            helpers=replace(
                self._image_reader,
                reader_python=_path_argument(self._reader_python) if needs_reader else None,
                renderer=_path_argument(self._renderer) if page else None,
                office_converter=_path_argument(self._office_converter) if office else None,
                office_work_root=_path_argument(self._office_work_root) if office else None,
            ),
        )

    def _google_session(
        self, command: str, turn: SourceTurn, scope: SourceScope, resource: str
    ) -> GoogleSourceSession:
        """Reuse or establish a Google session for this scope, resource and turn.

        A new session can refresh saved credentials or request consent. With a
        credential store, it is bound to the current turn and linked files or folders.
        Without that store, lookup, graph capture and evidence checking require an
        existing usable session. Later checks in the same tool call keep the first provider hold so a
        replacement connection cannot authorize that call. The next ordinary call clears it.

        Raises:
            SourceArchiveError: ``capability_unavailable`` without a client and account,
                or ``scope_denied`` on cancellation, missing persistent selections or a
                resource outside a file-only session's selection.
        """
        from tedd_knowledge_graph import source_google_oauth

        _require_active(turn)
        # An operation that already used provider bytes keeps that generation
        # through publication and viewing. Recovery authorizes new work, not
        # a paused old operation or a fresh sign-in on its behalf.
        if turn.provider_hold is not None:
            with turn.provider_hold():
                pass
        client, account = self._client, self._account
        if client is None or account is None:
            raise SourceArchiveError("capability_unavailable")
        persistent = self._credentials is not None
        if persistent and not (turn.google_files or turn.google_folders):
            raise SourceArchiveError("scope_denied")
        if self._credentials is not None:
            self._credential_root()
        session = self._google
        if (
            session is None
            or session.scope != scope
            or (not session.folder_ids and resource not in session.selected_ids)
            or (
                persistent
                and (
                    self._google_turn is not turn
                    or session.selected_ids != turn.google_files
                    or session.folder_ids != turn.google_folders
                )
            )
            or session.expires_at <= time.monotonic()
        ):
            if not persistent and command in {"lookup", "capture", "source-evidence"}:
                raise SourceArchiveError("scope_denied")
            self.close()
            session = source_google_oauth.sign_in(
                client,
                account=account,
                scope=scope,
                cancelled=turn.cancelled,
                credentials=self._credentials,
                selected_ids=turn.google_files if persistent else frozenset(),
                folder_ids=turn.google_folders if persistent else frozenset(),
            )
            self._google = session
            self._google_turn = turn
        _require_active(turn)
        with session.hold():
            pass
        if turn.provider_hold is None:
            turn.provider_hold = session.hold
        # Recheck after any unlocked sign-in/refresh, but never replace the
        # first fence with the replacement session's newer generation.
        with turn.provider_hold():
            pass
        if not session.folder_ids and resource not in session.selected_ids:
            self.close()
            raise SourceArchiveError("scope_denied")
        return session

    @contextmanager
    def _build_host(
        self,
        command: str,
        args: argparse.Namespace | IntakeFileRequest | ScopedSourceRequest,
        turn: SourceTurn,
        collecting: Callable[[GraphReadSession, SourceScope], AbstractContextManager[None]],
    ) -> Iterator[SourceHost]:
        """Yield a command host whose access, review and delivery hooks belong to this turn.

        Named owner-view calls select the private viewer. Flag arrays require --private-viewer.
        The viewer starts before command execution and closes on context exit. Its display
        callbacks take a turn delivery reservation. Owner review and export consent
        create their own confirmation windows when invoked.

        Raises:
            SourceArchiveError: ``capability_unavailable`` for owner-view flags without
                --private-viewer.
        """
        from tedd_knowledge_graph.source_viewer import PrivateViewer

        google = _GoogleAccess(
            command,
            turn,
            persistent=self._credentials is not None,
            session_for=partial(self._google_session, command, turn),
        )
        with ExitStack() as stack:
            viewer = None
            if command == "owner-view":
                if not isinstance(args, OwnerViewRequest) or not args.private_viewer:
                    raise SourceArchiveError("capability_unavailable")
                viewer = PrivateViewer()
                stack.callback(viewer.close)

            def display(excerpt: SourceExcerpt) -> None:
                assert viewer is not None
                with turn.delivery():
                    viewer.display(excerpt)

            def display_image(ref: SourceRef, png: bytes) -> None:
                assert viewer is not None
                with turn.delivery():
                    viewer.display_image(ref, png)

            def display_rendering(rendering: ReviewRendering, png: bytes) -> None:
                assert viewer is not None
                with turn.delivery():
                    viewer.display_rendering(rendering, png)

            def confirm_exports(description: str) -> bool:
                """Ask the owner to confirm export retention in a private window for this turn."""
                _require_active(turn)
                with closing(PrivateViewer(confirmation=True)) as confirmation:
                    return confirmation.confirm(description, turn.cancelled, exports=True)

            def review_owner_image(
                rendering: ReviewRendering, png: bytes, handoff: AbstractContextManager[None]
            ) -> bool:
                """Request private confirmation for an image under its handoff reservation."""
                _require_active(turn)
                with closing(PrivateViewer(confirmation=True)) as confirmation:
                    return confirmation.review_image(
                        rendering, png, turn.cancelled, handoff=handoff
                    )

            yield SourceHost(
                reader=self._reader,
                cancelled=turn.cancelled,
                reviews=turn.reviews,
                review_owner_image=review_owner_image,
                authorize_local=turn.authorize_local,
                export_root=self._browser_export_root,
                confirm_exports=confirm_exports if self._browser_export_root else None,
                check_retention=turn.check_retention,
                list_google=google.list_folder,
                prepare_google=google.prepare,
                acquire_google=google.acquire,
                provider_check=google.check,
                collecting=collecting,
                retain_delivery=partial(_retain_delivery, turn),
                display_owner=display if viewer else None,
                display_owner_image=display_image if viewer else None,
                display_owner_rendering=display_rendering if viewer else None,
            )

    def _request(
        self, command: str, arguments: list[str] | JsonObject, turn: SourceTurn
    ) -> CommandRequest | CheckMemoryRequest:
        """Build one source command request with the host's configuration and helper policy.

        The published schema identifies the input forms each command accepts. File intake
        also checks the local files selected for this turn.

        Raises:
            SourceArchiveError: ``invalid_request`` for malformed arguments or unsupported named fields.
        """
        if command == "lookup":
            return self.lookup_request(arguments)
        if command == "render-document":
            return self._render_document_request(arguments)
        if command == "import-exports":
            return self._import_exports_request(arguments)
        if command == "owner-view":
            return self._owner_view_request(arguments)
        if command == "render-image":
            if isinstance(arguments, dict):
                return RenderImageRequest.from_named(
                    self._config, arguments, host_helpers=self._image_reader
                )
            return RenderImageRequest.from_cli(
                self._parse(command, arguments), host_helpers=self._image_reader
            )
        if command == "inspect":
            if isinstance(arguments, dict):
                return InspectRequest.from_named(self._config, arguments)
            return InspectRequest.from_cli(self._parse(command, arguments))
        if command == "source-evidence":
            if isinstance(arguments, dict):
                return CheckMemoryRequest.from_named(self._config, arguments)
            return CheckMemoryRequest.from_cli(self._parse(command, arguments))
        if command == "capture-google":
            if isinstance(arguments, dict):
                return CaptureGoogleRequest.from_named(self._config, arguments)
            return CaptureGoogleRequest.from_cli(self._parse(command, arguments))
        if command == "list-google":
            if isinstance(arguments, dict):
                return ListGoogleRequest.from_named(self._config, arguments)
            return ListGoogleRequest.from_cli(self._parse(command, arguments))
        if command == "intake-file":
            return self._intake_request(arguments, turn)
        if isinstance(arguments, dict):
            if command != "capture":
                raise SourceArchiveError("invalid_request")
            arguments = bind_memory_flags(arguments)
        return self._parse(command, arguments)

    def lookup_request(self, arguments: list[str] | JsonObject) -> LookupRequest:
        """Parse named or CLI lookup arguments against the host configuration."""
        if isinstance(arguments, dict):
            return LookupRequest.from_named(self._config, arguments)
        return LookupRequest.from_cli(self._parse("lookup", arguments))

    def local_lookup(self, request: LookupRequest, turn: SourceTurn) -> JsonObject:
        """Discover metadata with local access checks and retain the final delivery reservation."""
        host = SourceHost(cancelled=turn.cancelled, retain_delivery=partial(_retain_delivery, turn))
        return _bounded(_run_command(request, host))

    def __call__(self, command: str, argv: list[str] | JsonObject, turn: SourceTurn) -> JsonObject:
        """Execute one source operation and bound its reply before returning it to the turn.

        Clear the previous local delivery reservation before parsing. Check cancellation
        before execution and again before returning. Close the Google session if the
        turn was cancelled during host execution.
        """
        turn.local_delivery_hold = None
        _require_active(turn)
        args = self._request(command, argv, turn)
        if command in {"capture-google", "list-google"} and self._client is None:
            raise SourceArchiveError("capability_unavailable")
        collecting = _collection_guard(command, args, turn)
        _require_active(turn)
        try:
            with self._build_host(command, args, turn, collecting) as host:
                if isinstance(args, CheckMemoryRequest):
                    result = _run_evidence(args, host)
                elif isinstance(args, argparse.Namespace) and command == "capture":
                    result = _run_bind_memory(args, self._config, host, turn)
                else:
                    result = _run_command(args, host)
                _require_active(turn)
                return _bounded(result)
        finally:
            if turn.cancelled.is_set():
                self.close()


def _path_argument(path: Path | None) -> str | None:
    return str(path) if path is not None else None


def _require_active(turn: SourceTurn) -> None:
    """Raise SourceArchiveError with ``scope_denied`` when the source turn is cancelled."""
    if turn.cancelled.is_set():
        raise SourceArchiveError("scope_denied")


@dataclass(frozen=True, repr=False)
class _GoogleAccess:
    command: str
    turn: SourceTurn
    persistent: bool
    session_for: Callable[[SourceScope, str], GoogleSourceSession]

    def _source_session(self, source: SourceMetadata) -> GoogleSourceSession:
        """Require retention permission for capture before selecting a scoped Google session."""
        if self.command in {"capture-google", "capture"}:
            self.turn.check_retention(source)
        return self.session_for(source.scope, source.source_id)

    def list_folder(self, scope: SourceScope, folder: str, page: str) -> dict[str, object]:
        """List one Google folder page and recheck cancellation before returning it.

        Raises:
            SourceArchiveError: ``scope_denied`` without persistent access and a turn-linked
                folder, or when the turn has been cancelled.
        """
        if not self.persistent or not self.turn.google_folders:
            raise SourceArchiveError("scope_denied")
        result = self.session_for(scope, folder).list_folder(folder, page)
        _require_active(self.turn)
        return result

    def prepare(self, source: SourceMetadata) -> SourceMetadata:
        return self._source_session(source).prepare(source)

    def acquire(self, source: SourceMetadata, maximum: int) -> bytes:
        payload = self._source_session(source).acquire(source, maximum)
        _require_active(self.turn)
        return payload

    def check(
        self, source: SourceMetadata, checksum: str, operation: str, audience: str
    ) -> AccessDecision:
        """Check live provider access for the source binding, operation and audience.

        Session acquisition can refuse the request. The provider check returns an
        allowed, denied or unknown decision and propagates reauthentication requests.
        """
        return self._source_session(source).check(source, checksum, operation, audience)


def _collection_guard(
    command: str,
    args: argparse.Namespace | IntakeFileRequest | ScopedSourceRequest,
    turn: SourceTurn,
) -> Callable[[GraphReadSession, SourceScope], AbstractContextManager[None]]:
    """Build a turn reservation bound to the request's session and set of subjects."""
    if isinstance(args, (ScopedSourceRequest, IntakeFileRequest)):
        expected_session, subjects = args.session, args.subject_ids
    else:
        expected_session = GraphReadSession(
            args.producer_agent_id, args.task_id, args.producer_run_id, args.consumer_id
        )
        subjects = args.source_subject_id if command == "capture" else args.subject_id

    @contextmanager
    def collecting(session: GraphReadSession, scope: SourceScope) -> Iterator[None]:
        """Hold turn delivery for the matching session and subject set.

        Raises:
            SourceArchiveError: ``scope_denied`` when the session or subjects differ.
        """
        if session != expected_session or set(scope.subject_ids) != set(subjects):
            raise SourceArchiveError("scope_denied")
        with turn.delivery():
            yield

    return collecting


def _retain_delivery(
    turn: SourceTurn, reservation: Callable[[], AbstractContextManager[None]]
) -> None:
    """Save the local reservation for the sender to enter during the transport write.

    A failure to enter it is translated to ``source_unavailable`` for filesystem,
    value or graph errors. Existing SourceArchiveError codes and errors from the
    transport write propagate.
    """
    import knowledge_graph_v4 as v4

    @contextmanager
    def local_release() -> Iterator[None]:
        with ExitStack() as ownership:
            try:
                ownership.enter_context(reservation())
            except SourceArchiveError:
                raise
            except (OSError, ValueError, v4.V4Error):
                raise SourceArchiveError("source_unavailable") from None
            # Transport exceptions propagate to the actual sender;
            # do not turn a partial write into a second response.
            yield

    turn.local_delivery_hold = local_release


def _store_path(config_path: Path) -> Path:
    import tedd_sources

    _, config = tedd_sources.load_config(config_path)
    return tedd_sources.graph.secure_state_path(config.get("store_path"), "Canonical store")


def _run_evidence(args: CheckMemoryRequest, host: SourceHost) -> dict[str, object]:
    import knowledge_graph_v4 as v4
    import tedd_sources

    store_path = _store_path(args.config)
    with v4.open_store(store_path, readonly=True) as store:
        return tedd_sources.evidence_command(args, store, store_path, host=host)


def _run_bind_memory(
    args: argparse.Namespace, config_path: Path, host: SourceHost, turn: SourceTurn
) -> dict[str, object]:
    """Run a review-safe graph capture tied to a saved source and the active turn.

    Dispatch through the graph CLI so dry-run and application follow its capture
    contract. A successful application that changes claims can report the saved
    source reference and IDs of the bound claims.

    Raises:
        SourceArchiveError: ``scope_denied`` for a mode other than review_safe or input
            from stdin, or ``capability_unavailable`` if the graph CLI cannot dispatch.
            Capture refusals use fixed status codes. A missing or stale review requires
            a new preview; private graph diagnostics stay local.
    """
    import knowledge_graph_v4 as v4
    import knowledge_graph_v4_capture as graph_capture
    import knowledge_graph_v4_cli as graph_cli
    from knowledge_graph_v4_integration import sanitize_review_safe_value
    from tedd_knowledge_graph.handoff_receipts import HandoffError

    store_path = _store_path(config_path)

    def capture(store: object, request: graph_capture.CaptureRequest) -> dict[str, object]:
        """Apply the graph capture request with its parsed source reference and host checks.

        A captured result with changed claims includes bound-stage receipts for those
        claims. Other results pass through.

        Raises:
            SourceArchiveError: ``scope_denied`` for missing input bytes, a missing source
                subscription, absent source or URI fields, or a cancelled turn.
        """
        from tedd_knowledge_graph.source_contracts import parse_source_uri

        if request.input_bytes is None or request.source_subscription_id is None:
            raise SourceArchiveError("scope_denied")
        packet = parse_json(request.input_bytes)
        source = packet.get("source") if isinstance(packet, dict) else None
        if not isinstance(source, dict):
            raise SourceArchiveError("scope_denied")
        uri = source.get("uri")
        if not isinstance(uri, str):
            raise SourceArchiveError("scope_denied")
        reference = parse_source_uri(uri)
        _require_active(turn)
        result = graph_capture.execute_capture(store, request, source_host=host)
        if result.get("status") == "captured" and isinstance(store, v4.KnowledgeGraphV4):
            changed = result.get("changed_ids")
            if isinstance(changed, list):
                bound = [
                    SourceProgress(
                        "bound",
                        ref=reference,
                        memory_id=str(record["record_id"]),
                    )
                    for record in store.get_records(str(item) for item in changed)
                    if record.get("collection") == "claims"
                ]
                if bound:
                    result = {
                        **result,
                        "stage": "bound",
                        "bound_memories": [item.as_dict() for item in bound],
                    }
        return result

    def refusal(code: str) -> SourceArchiveError:
        """Release a file or graph diagnostic only within the caller's current subscription."""
        if code != "scope_denied":
            session = GraphReadSession(
                args.producer_agent_id, args.task_id, args.producer_run_id, args.consumer_id
            )
            scope = GraphReadScope(ReadScopeKind.SUBSCRIPTION, args.source_subscription_id)
            try:
                with v4.open_store(store_path, readonly=True) as reader:
                    authorized_scope(reader, session, scope, tuple(args.source_subject_id or ()))
            except (SourceArchiveError, OSError, v4.V4Error):
                return SourceArchiveError("scope_denied")
        _require_active(turn)
        return SourceArchiveError(code)

    if args.mode != "review_safe" or args.input == "-":
        raise SourceArchiveError("scope_denied")
    if any(
        "\x00" in path for path in (args.input, args.plan_output, args.expect_plan_file) if path
    ):
        raise SourceArchiveError("invalid_request")
    try:
        response = graph_cli.handle_v4_command(
            args,
            db_path=store_path,
            capture_handler=capture,
            review_sanitizer=sanitize_review_safe_value,
        )
    except graph_cli.V4CLIError as error:
        if error.code is None:
            raise
        raise refusal(error.code) from error
    except (v4.PlanTokenError, v4.ConcurrencyConflict) as error:
        raise refusal("review_required") from error
    except v4.SubscriptionError as error:
        raise SourceArchiveError("scope_denied") from error
    except (CapturePacketError, HandoffError) as error:
        raise refusal("invalid_request") from error
    except OSError as error:
        raise refusal("source_unavailable") from error
    if response is None:
        raise SourceArchiveError("capability_unavailable")
    return dict(response)


def _run_command(request: CommandRequest, host: SourceHost) -> dict[str, object]:
    import tedd_sources

    return tedd_sources.execute(request, host=host)


def _bounded(result: dict[str, object]) -> JsonObject:
    """Check that the encoded response fits the limit for its payload before returning it.

    Use the MCP response byte limit for a result with PNG data and the manifest
    byte limit for other results. Exceeding the limit raises SourceArchiveError
    with ``limit_exceeded``.
    """
    limit = MAX_RESPONSE_BYTES if "png_base64" in result else MANIFEST_BYTES
    return cast(JsonObject, parse_json(encode(result), maximum_bytes=limit))


def main(argv: list[str] | None = None) -> int:
    """Serve the source MCP endpoint on stdio with the configured host capabilities.

    Warm and cold Mac reader configurations are mutually exclusive and cannot be
    combined with individual helper options. Release the operation's cached Google
    session when serving ends and return the transport's exit code.
    """
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--google-client", type=Path)
    parser.add_argument("--google-account")
    parser.add_argument(
        "--google-credentials",
        type=Path,
        help="Existing private credential root; enables approved read-only reuse",
    )
    parser.add_argument("--reader-python", type=Path, help="Qualified host-owned document reader")
    parser.add_argument(
        "--browser-export-root",
        type=Path,
        help="Approved ordinary-only export root; imports require private owner confirmation",
    )
    parser.add_argument("--renderer", type=Path, help="Qualified host-owned PDF renderer")
    parser.add_argument("--svg-renderer", type=Path, help="Qualified private resvg executable")
    parser.add_argument("--svg-font", type=Path, help="Qualified fixed SVG font")
    parser.add_argument("--av1-validator", type=Path, help="Qualified private strict AV1 helper")
    parser.add_argument(
        "--office-converter", type=Path, help="Approved isolated LibreOffice executable"
    )
    parser.add_argument(
        "--office-work-root", type=Path, help="Existing private disposable-conversion root"
    )
    parser.add_argument(
        "--mac-reader-runtime-config",
        type=Path,
        help="Existing private enrollment for the supported warm Mac reader runtime",
    )
    parser.add_argument(
        "--mac-reader-cold-config",
        type=Path,
        help="Existing private entitlement for the dedicated cold Mac reader runtime",
    )
    args = parser.parse_args(argv)
    if (args.google_client is None) != (args.google_account is None) or (
        args.google_credentials is not None and args.google_client is None
    ):
        parser.error("Google API access requires both --google-client and --google-account")
    if args.renderer is not None and args.reader_python is None:
        parser.error("PDF viewing requires both host-owned reader and renderer")
    legacy_reader_options = (
        args.reader_python,
        args.renderer,
        args.svg_renderer,
        args.svg_font,
        args.av1_validator,
        args.office_converter,
        args.office_work_root,
    )
    if args.mac_reader_runtime_config is not None and args.mac_reader_cold_config is not None:
        parser.error("Warm and cold Mac reader configurations are mutually exclusive")
    if (
        args.mac_reader_runtime_config is not None or args.mac_reader_cold_config is not None
    ) and any(option is not None for option in legacy_reader_options):
        parser.error("Mac reader configuration cannot be combined with legacy readers")
    reader: SourceReader | None = None
    if args.mac_reader_runtime_config is not None:
        try:
            reader = load_mac_reader(args.mac_reader_runtime_config)
        except SourceArchiveError:
            parser.error("Mac reader runtime configuration is invalid")
    elif args.mac_reader_cold_config is not None:
        try:
            reader = load_mac_cold_reader(args.mac_reader_cold_config)
        except SourceArchiveError:
            parser.error("Mac reader cold configuration is invalid")
    operation = SourceOperations(
        args.config,
        args.google_client,
        args.google_account,
        reader_python=args.reader_python,
        browser_export_root=args.browser_export_root,
        renderer=args.renderer,
        svg_renderer=args.svg_renderer,
        svg_font=args.svg_font,
        av1_validator=args.av1_validator,
        office_converter=args.office_converter,
        office_work_root=args.office_work_root,
        credentials=CredentialStore(args.google_credentials) if args.google_credentials else None,
        reader=reader,
    )
    try:
        return serve(SourceMcpServer(operation, control=operation.control), *stdio_streams())
    finally:
        operation.close()


if __name__ == "__main__":
    raise SystemExit(main())

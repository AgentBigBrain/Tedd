"""Read-only MCP lifecycle and stdio dispatch over ``GraphReadService``.

``McpLifecycle`` implements the JSON-RPC lifecycle that MCP endpoints share:
``initialize`` first, then ``ping``, ``tools/list`` and ``tools/call``, with
notifications left unanswered. ``McpServer`` is the graph endpoint. It offers
the four tools in ``TOOLS`` (``brain_status``, ``recall_context``,
``search_memory``, ``pull_changes``), checks their arguments and forwards them
to the read service it was given. ``serve`` reads newline-delimited requests
from a binary stream and writes each response as one line; ``stdio_streams``
returns the process streams for it.

This module opens no store and reads no configuration; the caller builds the
read service. A refused tool argument or a ``GraphReadError`` is returned as a
tool result marked ``isError`` with a category and a short message, not as a
protocol error. Request decoding, size limits and response encoding are in
``v4_mcp_contracts``.
"""

from __future__ import annotations

import sys
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import BinaryIO, Protocol, TextIO, cast

from .v4_application_contracts import (
    MAX_CURSOR_CHARS,
    BrainStatusRequest,
    GraphReadError,
    GraphReadErrorCategory,
    GraphReadResult,
    GraphReadScope,
    GraphReadSession,
    JsonObject,
    JsonValue,
    PullChangesRequest,
    ReadScopeKind,
    RecallContextRequest,
    SearchMemoryRequest,
)
from .v4_mcp_contracts import (
    INITIALIZATION_REQUIRED,
    INTERNAL_ERROR,
    INVALID_PARAMS,
    METHOD_NOT_FOUND,
    SUPPORTED_PROTOCOL_VERSIONS,
    McpProtocolError,
    decode_request_line,
    encode_response,
    error_message,
    result_message,
)


class GraphReadOperations(Protocol):
    def brain_status(self, request: BrainStatusRequest) -> GraphReadResult: ...

    def recall_context(self, request: RecallContextRequest) -> GraphReadResult: ...

    def search_memory(self, request: SearchMemoryRequest) -> GraphReadResult: ...

    def pull_changes(self, request: PullChangesRequest) -> GraphReadResult: ...


_ANNOTATIONS: JsonObject = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "openWorldHint": False,
    "idempotentHint": True,
}


def _schema(properties: JsonObject, required: list[str]) -> JsonObject:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": cast(list[JsonValue], list(required)),
    }


TOOLS: tuple[JsonObject, ...] = (
    {
        "name": "brain_status",
        "description": (
            "Global health and store metadata for explicit maintenance. No records. "
            "Skip for project recall. Verified intake already checks health and inbox."
        ),
        "inputSchema": _schema(
            {"consumer_id": {"type": "string", "maxLength": 512}},
            [],
        ),
        "annotations": _ANNOTATIONS,
    },
    {
        "name": "recall_context",
        "description": (
            "After verified intake and inbox review, start with max_items 12 and max_chars "
            "2200 for the approved subscription's "
            "facts dated by evidence or assertion, preferences, "
            "waiting counts for accepted work, proposals and unfolded notes, overdue details "
            "and recent records. In a crowded single-subject view up to three successful "
            "checks can give way to earlier accepted decisions and at most one overdue "
            "reminder. Look up missing receipts separately. Check omissions. Read-only."
        ),
        "inputSchema": _schema(
            {
                "subscription_id": {"type": "string", "maxLength": 512},
                "consumer_id": {"type": "string", "maxLength": 512},
                "agent_id": {"type": "string", "maxLength": 512},
                "task_id": {"type": "string", "maxLength": 512},
                "run_id": {"type": "string", "maxLength": 512},
                "max_items": {"type": "integer", "minimum": 1, "maximum": 500},
                "max_chars": {"type": "integer", "minimum": 1, "maximum": 100000},
            },
            ["subscription_id", "consumer_id", "agent_id", "task_id"],
        ),
        "annotations": _ANNOTATIONS,
    },
    {
        "name": "search_memory",
        "description": (
            "For missing evidence, use the same verified scope. Start with limit 1, max_chars "
            "1500 and a whole name, title or precise words. Check what the record says. "
            "A full match may only mention the topic. An empty truncated page means a match "
            "did not fit. Report the limit and stop without retry. An empty search cannot "
            "prove absence. For more pages within budget, offset by total shown (up to 100). "
            "Stop on watermark or effective date changes. "
            "Use literal words. A single trailing * on an unquoted ASCII word with at least "
            "four letters or digits matches prefixes. Exact IDs lead all_terms matches. "
            "Auto can fall back to any_terms on a multi-term miss, omitting common function "
            "words and single characters. Set match all for strict search or any to rank "
            "by distinct terms matched. Partial results support only matched_terms. "
            "Current order favors current evidence in ties. For past decisions or replaced "
            "facts use history on a topic search. Both orders can mix periods. Check "
            "claim_period, status, authority, conflicts and omissions. "
            "In subject mode use one full current name or nickname. Omit facet to find the "
            "entity or give an exact fact key for effective facts. Clarify ambiguous or "
            "unconfirmed identities. Search the name and topic for older mentions. "
            "Read-only. No source bytes, acknowledgement or scope expansion."
        ),
        "inputSchema": _schema(
            {
                "subscription_id": {"type": "string", "maxLength": 512},
                "consumer_id": {"type": "string", "maxLength": 512},
                "agent_id": {"type": "string", "maxLength": 512},
                "task_id": {"type": "string", "maxLength": 512},
                "run_id": {"type": "string", "maxLength": 512},
                "query": {"type": "string", "minLength": 1, "maxLength": 2000},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                "max_chars": {"type": "integer", "minimum": 2, "maximum": 100000},
                "match": {"type": "string", "enum": ["auto", "all", "any", "subject"]},
                "order": {"type": "string", "enum": ["current", "history"]},
                "facet": {"type": "string", "minLength": 1, "maxLength": 512},
                "offset": {"type": "integer", "minimum": 0, "maximum": 100},
            },
            ["subscription_id", "consumer_id", "agent_id", "task_id", "query"],
        ),
        "annotations": _ANNOTATIONS,
    },
    {
        "name": "pull_changes",
        "description": "Review pending changes in the verified subscription without acknowledgement.",
        "inputSchema": _schema(
            {
                "subscription_id": {"type": "string", "maxLength": 512},
                "consumer_id": {"type": "string", "maxLength": 512},
                "agent_id": {"type": "string", "maxLength": 512},
                "task_id": {"type": "string", "maxLength": 512},
                "run_id": {"type": "string", "maxLength": 512},
                "through_watermark": {"type": "integer", "minimum": 0},
                "cursor": {"type": "string", "maxLength": MAX_CURSOR_CHARS},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500},
            },
            ["subscription_id", "consumer_id", "agent_id", "task_id"],
        ),
        "annotations": _ANNOTATIONS,
    },
)


class McpLifecycle(ABC):
    """Shared bounded lifecycle; each endpoint supplies its own finite tools."""

    def __init__(self, *, name: str, instructions: str, tools: tuple[JsonObject, ...]) -> None:
        self._name = name
        self._instructions = instructions
        self._tools = tools
        self._initialized = False

    def dispatch_line(self, line: bytes) -> JsonObject | None:
        """Decode one request line, dispatch it and return the response, if there is one.

        A request without an ``id`` is a notification and returns ``None``. Only
        ``notifications/initialized`` is passed on to dispatch, and an error it raises
        is discarded; every other notification is ignored without looking at its
        parameters.

        Failures are returned as JSON-RPC error messages instead of raised: a line that
        cannot be decoded and a ``McpProtocolError`` from dispatch keep their own code
        and message, and any other exception becomes ``INTERNAL_ERROR`` with a fixed
        message.
        """
        try:
            request = decode_request_line(line)
        except McpProtocolError as error:
            return error_message(error.request_id, error.code, str(error))
        if "id" not in request:
            # JSON-RPC notifications are deliberately fire-and-forget.  The
            # lifecycle notification is the sole notification with server
            # state to advance; all other methods are ignored before service
            # dispatch, even when their params would otherwise be invalid.
            if cast(str, request["method"]) == "notifications/initialized":
                try:
                    self._dispatch(None, "notifications/initialized", request.get("params"))
                except (McpProtocolError, ValueError):
                    pass
            return None
        identifier = request.get("id")
        request_id = (
            identifier
            if isinstance(identifier, (str, int)) and not isinstance(identifier, bool)
            else None
        )
        method = cast(str, request["method"])
        try:
            response = self._dispatch(request_id, method, request.get("params"))
        except McpProtocolError as error:
            return error_message(request_id, error.code, str(error))
        except Exception:
            return error_message(request_id, INTERNAL_ERROR, "request could not be completed")
        return response

    def receive_line(self, line: bytes, reply: Callable[[JsonObject], None]) -> None:
        """Dispatch one input line and invoke the reply callback only when a response is due."""
        response = self.dispatch_line(line)
        if response is not None:
            reply(response)

    def close(self) -> None:
        """Release endpoint-specific resources when the transport closes."""
        return None

    def _dispatch(
        self, request_id: str | int | None, method: str, params: JsonValue | None
    ) -> JsonObject | None:
        """Dispatch an initialized session or require the initialize method for its first request.

        The initialized notification produces no reply. Unsupported methods raise
        McpProtocolError with METHOD_NOT_FOUND.
        """
        if not self._initialized:
            if method != "initialize":
                raise McpProtocolError(INITIALIZATION_REQUIRED, "initialization is required")
            return self._initialize(request_id, params)
        if method == "notifications/initialized":
            if request_id is not None:
                raise McpProtocolError(INVALID_PARAMS, "initialized must be a notification")
            return None
        if method == "ping":
            self._require_empty_params(params)
            return {"jsonrpc": "2.0", "id": request_id, "result": {}}
        if method == "tools/list":
            self._require_empty_params(params)
            return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": list(self._tools)}}
        if method == "tools/call":
            return self._call_tool(request_id, params)
        raise McpProtocolError(METHOD_NOT_FOUND, "method is not supported")

    def _initialize(self, request_id: str | int | None, params: JsonValue | None) -> JsonObject:
        """Negotiate the protocol version and mark the lifecycle initialized.

        Use the requested version if supported, otherwise return the first supported
        version. Malformed parameters raise McpProtocolError with INVALID_PARAMS.
        """
        values = self._params(params)
        self._closed_protocol(values, {"protocolVersion", "clientInfo", "capabilities"})
        version = values.get("protocolVersion")
        if not isinstance(version, str):
            raise McpProtocolError(INVALID_PARAMS, "protocolVersion is required")
        client_info = values.get("clientInfo")
        if client_info is not None and not isinstance(client_info, dict):
            raise McpProtocolError(INVALID_PARAMS, "clientInfo must be an object")
        capabilities = values.get("capabilities")
        if capabilities is not None and not isinstance(capabilities, dict):
            raise McpProtocolError(INVALID_PARAMS, "capabilities must be an object")
        negotiated = (
            version if version in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
        )
        self._initialized = True
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": negotiated,
                "serverInfo": {"name": self._name, "version": "1.2.0-rc.20"},
                "instructions": self._instructions,
                "capabilities": {"tools": {"listChanged": False}},
            },
        }

    @staticmethod
    def _params(params: JsonValue | None) -> JsonObject:
        """Return the parameter object, treating absent or null parameters as empty.

        Raise McpProtocolError with INVALID_PARAMS for other values.
        """
        if params is None:
            return {}
        if not isinstance(params, dict):
            raise McpProtocolError(INVALID_PARAMS, "params must be an object")
        return params

    def _require_empty_params(self, params: JsonValue | None) -> None:
        """Accept omitted parameters or an object containing only permitted request metadata."""
        self._closed_protocol(self._params(params), set())

    @staticmethod
    def _closed_protocol(values: JsonObject, allowed: set[str]) -> None:
        """Check the allowed request fields and the optional protocol metadata.

        Raise McpProtocolError with INVALID_PARAMS for an unknown top-level field,
        non-object metadata, or a progress token other than a string or nonboolean number.
        """
        if set(values) - (allowed | {"_meta"}):
            raise McpProtocolError(INVALID_PARAMS, "request contains unsupported fields")
        if "_meta" not in values:
            return
        metadata = values["_meta"]
        if not isinstance(metadata, dict):
            raise McpProtocolError(INVALID_PARAMS, "request metadata must be an object")
        if "progressToken" in metadata:
            token = metadata["progressToken"]
            if isinstance(token, bool) or not isinstance(token, (str, int, float)):
                raise McpProtocolError(INVALID_PARAMS, "progressToken must be a string or number")
        # Transport metadata is never forwarded as graph arguments or echoed.
        # A separately qualified source endpoint validates its host binding.

    @abstractmethod
    def _call_tool(self, request_id: str | int | None, params: JsonValue | None) -> JsonObject:
        """Dispatch only the endpoint's declared tools."""
        raise NotImplementedError


class McpServer(McpLifecycle):
    """The read-only graph endpoint over the shared MCP lifecycle."""

    def __init__(self, service: GraphReadOperations) -> None:
        super().__init__(
            name="tedd-graph",
            instructions=(
                "For project reads use verified intake, scoped context and search for gaps. "
                "Global status is for maintenance. Tools are read-only and never acknowledge changes."
            ),
            tools=TOOLS,
        )
        self._service = service

    def _call_tool(self, request_id: str | int | None, params: JsonValue | None) -> JsonObject:
        """Run a declared graph tool and return its payload or a categorized tool error.

        Unknown tools and malformed protocol parameters raise McpProtocolError. A graph
        read failure or invalid tool input instead becomes an error in the result.
        """
        values = self._params(params)
        self._closed_protocol(values, {"name", "arguments"})
        name = values.get("name")
        arguments = values.get("arguments", {})
        if not isinstance(name, str) or name not in {tool["name"] for tool in TOOLS}:
            raise McpProtocolError(METHOD_NOT_FOUND, "tool is not supported")
        if not isinstance(arguments, dict):
            raise McpProtocolError(INVALID_PARAMS, "tool arguments must be an object")
        try:
            payload = self._tool_payload(name, arguments)
        except GraphReadError as error:
            return self._tool_error(request_id, str(error), error.category)
        except ValueError as error:
            return self._tool_error(request_id, str(error), GraphReadErrorCategory.INVALID_REQUEST)
        try:
            return result_message(request_id, payload)
        except McpProtocolError:
            return self._tool_error(
                request_id,
                "tool response exceeds protocol limits",
                GraphReadErrorCategory.INTERNAL_ERROR,
            )

    def _tool_payload(self, name: str, values: JsonObject) -> JsonObject:
        """Check the arguments of one declared tool, call the service, return its payload.

        ``brain_status`` accepts only an optional ``consumer_id`` and reads in global
        scope without a session identity. The other tools read in subscription scope
        and require ``subscription_id``, ``consumer_id``, ``agent_id`` and ``task_id``;
        ``run_id`` is optional. An identifier is non-empty text of at most 512
        characters without leading or trailing whitespace.

        Defaults and ranges: ``recall_context`` takes ``max_items`` 100 (1 to 500) and
        ``max_chars`` 50000 (1 to 100000); ``search_memory`` takes ``limit`` 10 (1 to
        100), ``offset`` 0 (0 to 100), ``max_chars`` 12000 (2 to 100000),
        ``match`` ``auto`` and ``order`` ``current``. Only ``subject`` search accepts
        an optional ``facet`` (1 to 512 characters). Only topic searches
        accept ``order="history"``.
        ``pull_changes`` takes ``limit`` 100 (1 to 500). Any ``name`` other than the
        first three is handled as ``pull_changes``, so the caller must have checked it
        against ``TOOLS``.

        Raises:
            ValueError: When ``values`` holds a field the tool does not declare, a
                required identifier is missing, or a value has the wrong type or is
                out of range.
            GraphReadError: When the read service refuses or fails the request.
        """
        if name == "brain_status":
            self._closed(values, {"consumer_id"})
            consumer_id = self._optional_identifier(values.get("consumer_id"), "consumer_id")
            result = self._service.brain_status(
                BrainStatusRequest(
                    session=GraphReadSession(None, None, None, None),
                    scope=GraphReadScope(ReadScopeKind.GLOBAL_CLI),
                    consumer_id=consumer_id,
                )
            )
            return result.payload
        if name == "recall_context":
            self._closed(
                values,
                {
                    "subscription_id",
                    "consumer_id",
                    "agent_id",
                    "task_id",
                    "run_id",
                    "max_items",
                    "max_chars",
                },
            )
            session, subscription_id = self._subscription(values)
            result = self._service.recall_context(
                RecallContextRequest(
                    session=session,
                    scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, subscription_id),
                    max_items=self._integer(
                        values.get("max_items", 100), "max_items", minimum=1, maximum=500
                    ),
                    max_chars=self._integer(
                        values.get("max_chars", 50_000), "max_chars", minimum=1, maximum=100_000
                    ),
                )
            )
            return result.payload
        if name == "search_memory":
            self._closed(
                values,
                {
                    "subscription_id",
                    "consumer_id",
                    "agent_id",
                    "task_id",
                    "run_id",
                    "query",
                    "limit",
                    "max_chars",
                    "match",
                    "facet",
                    "order",
                    "offset",
                },
            )
            session, subscription_id = self._subscription(values)
            query = self._optional_string(values.get("query"), "query", maximum=2000)
            match = values.get("match", "auto")
            if match not in ("auto", "all", "any", "subject"):
                raise ValueError("match must be auto, all, any or subject")
            order = values.get("order", "current")
            if order != "current" and (order != "history" or match == "subject"):
                raise ValueError("order must be current, or history for topic searches")
            facet = self._optional_string(values.get("facet"), "facet", maximum=512)
            if "facet" in values and (match != "subject" or not facet or not facet.strip()):
                raise ValueError("facet requires subject mode and a fact key")
            if query is None or not query.strip():
                raise ValueError("query is required")
            return self._service.search_memory(
                SearchMemoryRequest(
                    session=session,
                    scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, subscription_id),
                    query=query,
                    limit=self._integer(values.get("limit", 10), "limit", minimum=1, maximum=100),
                    max_chars=self._integer(
                        values.get("max_chars", 12_000), "max_chars", minimum=2, maximum=100_000
                    ),
                    match=str(match),
                    order=str(order),
                    facet=facet,
                    offset=self._integer(values.get("offset", 0), "offset", minimum=0, maximum=100),
                )
            ).payload
        self._closed(
            values,
            {
                "subscription_id",
                "consumer_id",
                "agent_id",
                "task_id",
                "run_id",
                "through_watermark",
                "cursor",
                "limit",
            },
        )
        session, subscription_id = self._subscription(values)
        result = self._service.pull_changes(
            PullChangesRequest(
                session=session,
                scope=GraphReadScope(ReadScopeKind.SUBSCRIPTION, subscription_id),
                since_watermark=0,
                through_watermark=self._optional_integer(
                    values.get("through_watermark"), "through_watermark", minimum=0
                ),
                cursor=self._optional_string(
                    values.get("cursor"), "cursor", maximum=MAX_CURSOR_CHARS
                ),
                limit=self._integer(values.get("limit", 100), "limit", minimum=1, maximum=500),
            )
        )
        return result.payload

    def _subscription(self, values: JsonObject) -> tuple[GraphReadSession, str]:
        subscription_id = self._identifier(values.get("subscription_id"), "subscription_id")
        return (
            GraphReadSession(
                self._identifier(values.get("agent_id"), "agent_id"),
                self._identifier(values.get("task_id"), "task_id"),
                self._optional_identifier(values.get("run_id"), "run_id"),
                self._identifier(values.get("consumer_id"), "consumer_id"),
            ),
            subscription_id,
        )

    @staticmethod
    def _closed(values: JsonObject, allowed: set[str]) -> None:
        """Raise ValueError if tool arguments contain a field outside the allowed set."""
        if set(values) - allowed:
            raise ValueError("request contains unsupported fields")

    @staticmethod
    def _integer(value: JsonValue, label: str, *, minimum: int, maximum: int | None = None) -> int:
        """Accept an integer within inclusive bounds, raising ValueError for booleans or violations."""
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or value < minimum
            or maximum is not None
            and value > maximum
        ):
            raise ValueError(f"{label} is invalid")
        return value

    @classmethod
    def _optional_integer(cls, value: JsonValue | None, label: str, *, minimum: int) -> int | None:
        if value is None:
            return None
        return cls._integer(value, label, minimum=minimum)

    @staticmethod
    def _optional_string(value: JsonValue | None, label: str, *, maximum: int) -> str | None:
        """Accept missing text or a string within the character limit, else raise ValueError."""
        if value is None:
            return None
        if not isinstance(value, str) or len(value) > maximum:
            raise ValueError(f"{label} is invalid")
        return value

    @classmethod
    def _identifier(cls, value: JsonValue | None, label: str) -> str:
        """Require a nonempty identifier with no surrounding whitespace, up to 512 characters.

        Raise ValueError if it is missing or malformed.
        """
        result = cls._optional_identifier(value, label)
        if result is None:
            raise ValueError(f"{label} is required")
        return result

    @staticmethod
    def _optional_identifier(value: JsonValue | None, label: str) -> str | None:
        """Return None for an omitted ID and reject malformed or oversized text with ValueError."""
        if value is None:
            return None
        if not isinstance(value, str) or not value or value != value.strip() or len(value) > 512:
            raise ValueError(f"{label} is invalid")
        return value

    @staticmethod
    def _tool_error(
        request_id: str | int | None,
        message: str,
        category: GraphReadErrorCategory,
    ) -> JsonObject:
        """Return a tool error, replacing long or newline-containing messages with a fixed denial."""
        safe_message = (
            message if len(message) <= 160 and "\n" not in message else "tool request was denied"
        )
        return result_message(
            request_id,
            {"category": category.value, "error": safe_message, "isError": True},
            is_error=True,
        )


def serve(
    server: McpLifecycle, input_stream: BinaryIO, output_stream: BinaryIO, error_stream: TextIO
) -> int:
    """Serve newline-delimited bytes. Diagnostics are intentionally category-only."""

    output_lock = threading.Lock()
    failed = threading.Event()

    def reply(response: JsonObject) -> None:
        with output_lock:
            if failed.is_set():
                return
            try:
                packet = encode_response(response) + b"\n"
                output_stream.write(packet)
                output_stream.flush()
            except McpProtocolError:
                failed.set()
                error_stream.write("mcp response rejected\n")
                error_stream.flush()
            except OSError:
                failed.set()
        if failed.is_set():
            # An asynchronous operation may fail while the reader waits for its
            # next line. Revoke authority now, not only after input EOF. Never
            # wait for publication while holding the transport output lock.
            server.close()

    try:
        while not failed.is_set():
            line = input_stream.readline(1_048_578)
            if not line:
                return 0
            if len(line) > 1_048_577 and not line.endswith(b"\n"):
                while line and not line.endswith(b"\n"):
                    line = input_stream.readline(65_536)
                reply(error_message(None, -32001, "request exceeds protocol limits"))
            else:
                server.receive_line(line.rstrip(b"\n"), reply)
        return 1
    finally:
        server.close()


def stdio_streams() -> tuple[BinaryIO, BinaryIO, TextIO]:
    """Return the binary stdin, binary stdout and text stderr of this process."""
    return sys.stdin.buffer, sys.stdout.buffer, sys.stderr


__all__ = ["McpServer", "TOOLS", "serve", "stdio_streams"]

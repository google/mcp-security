# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Local MCP gateway between the agent and the SecOps tools.

The agent reaches this gateway over stdio. The gateway:
  * holds the Google Cloud token and VT_APIKEY, which never reach the agent;
  * exposes only the read-only tools in ALLOWED_TOOLS;
  * fills in the Chronicle tenant arguments itself, under the names each tool
    declares (project_id or projectId), and hides them in results;
  * restores real values in tool arguments and redacts every result,
    including error text, then checks the result for leaks;
  * labels every result with a status, so a failed lookup is never
    mistaken for "no evidence".
"""

import argparse
import asyncio
import contextlib
import copy
import enum
import json
import logging
import os
import re
import shlex
import shutil
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .auth import GoogleAuthTransport
from .redaction import (
    SVC,
    TOKEN_RE,
    USER,
    PlaceholderError,
    Redactor,
    TokenMap,
    ips_in,
    is_internal_ip,
)

logger = logging.getLogger(__name__)

CHRONICLE = "chronicle"
GTI = "gti"

# Read-only tools only. Everything else the upstream servers offer, including
# every tool that writes or uploads, is hidden from the agent.
ALLOWED_TOOLS = {
    CHRONICLE: frozenset(
        {
            "get_security_alert",
            "list_security_alerts",
            "udm_search",
            "translate_udm_query",
            "summarize_entity",
            "get_ioc_match",
            "get_rule",
            "list_rule_detections",
        }
    ),
    GTI: frozenset(
        {
            "get_ip_address_report",
            "get_domain_report",
            "get_file_report",
            "get_url_report",
        }
    ),
}
assert not ALLOWED_TOOLS[CHRONICLE] & ALLOWED_TOOLS[GTI], "tool names must be unique"
REQUIRED_TOOLS = {
    CHRONICLE: frozenset({"get_security_alert", "udm_search"}),
    GTI: frozenset({"get_ip_address_report"}),
}
# The tenant arguments, in the snake_case form used by Upstream.tenant. Live
# Chronicle OneMCP declares them in camelCase (projectId, customerId).
TENANT_ARGS = ("project_id", "customer_id", "region")
_TENANT_KEY_FORMS = {
    "project_id": ("project_id", "projectId"),
    "customer_id": ("customer_id", "customerId"),
    "region": ("region",),
}
_TENANT_NORMAL_FORMS = frozenset(
    re.sub(r"[-_]", "", form).lower()
    for forms in _TENANT_KEY_FORMS.values()
    for form in forms
)
# Restored values in these arguments are escaped for UDM string literals.
UDM_QUERY_ARGS = frozenset({("udm_search", "query"), ("summarize_entity", "query")})

DEFAULT_GTI_COMMAND = [
    "uv",
    "run",
    "--directory",
    str(Path(__file__).resolve().parents[3] / "server" / "gti"),
    "gti_mcp",
]


class Status(enum.StrEnum):
    OK = "OK"
    EMPTY = "EMPTY"
    NOT_FOUND = "NOT_FOUND"
    AUTH = "AUTH"
    QUOTA = "QUOTA"
    UPSTREAM_ERROR = "UPSTREAM_ERROR"
    REDACTION_ERROR = "REDACTION_ERROR"
    UNRESOLVED_PLACEHOLDER = "UNRESOLVED_PLACEHOLDER"
    DENIED = "DENIED"
    SKIPPED = "SKIPPED"


# Statuses that carry an answer. Every other status means the lookup did not happen.
ANSWER_STATUSES = frozenset({Status.OK, Status.EMPTY, Status.NOT_FOUND})

# Matched against error text. Bare status codes are not used, because a hash
# or a line number can contain "429" or "401". When in doubt the result is an
# error, never an answer: a false "not found" is the worst outcome.
_ERROR_PATTERNS = (
    (
        Status.QUOTA,
        re.compile(
            r"quota|resource_exhausted|rate.?limit|too many requests", re.IGNORECASE
        ),
    ),
    (
        Status.AUTH,
        re.compile(
            r"unauthenticated|unauthorized|permission_denied|permission denied|forbidden"
            r"|wrongcredentials|authenticationrequired",
            re.IGNORECASE,
        ),
    ),
    (Status.NOT_FOUND, re.compile(r"NotFoundError|\bNOT_FOUND\b|\b404 Not Found\b")),
)
# The region becomes part of a host name, so it must be a single DNS label that
# neither starts nor ends with a hyphen.
_REGION_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?")
# Chronicle resource names carry the numeric project number, which is a tenant
# value even when CHRONICLE_PROJECT_ID is a string ID.
# The end of a text that stops inside a placeholder, such as "[[USER_0" or "[".
_OPEN_PLACEHOLDER_RE = re.compile(r"\[(?:\[[A-Z_0-9]*\]?)?$")
_PROJECT_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_-])projects/\d+(?=/locations/)")


class MissingToolsError(RuntimeError):
    """An upstream server does not offer a tool the gateway requires."""

    def __init__(self, missing: list[str]) -> None:
        super().__init__("Required tools are missing: " + ", ".join(missing))
        self.missing = missing


class ToolSession(Protocol):
    async def list_tools(
        self, *, params: types.PaginatedRequestParams | None = None
    ) -> types.ListToolsResult: ...

    async def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> types.CallToolResult: ...


@dataclass
class Upstream:
    name: str
    session: ToolSession
    tenant: dict[str, str] = field(default_factory=dict)
    concurrency: int = 4

    def __post_init__(self) -> None:
        self.limit = asyncio.Semaphore(self.concurrency)


def classify_error(text: str) -> Status:
    for status, pattern in _ERROR_PATTERNS:
        if pattern.search(text):
            return status
    return Status.UPSTREAM_ERROR


def _is_empty(payload: Any) -> bool:
    if payload in (None, "", [], {}):
        return True
    if isinstance(payload, dict):
        return all(value in (None, "", [], {}, 0, False) for value in payload.values())
    return False


def escape_udm_string(value: str, regex: bool = False) -> str:
    """Escape a restored value for a UDM string literal, or a /regex/ literal.

    A newline or carriage return would end the literal, and in a regex literal
    an unescaped "/" would end it.
    """
    value = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )
    return value.replace("/", "\\/") if regex else value


def _in_regex_literal(text: str) -> list[bool]:
    """For each placeholder in text, whether it sits inside a UDM /regex/ literal.

    Placeholders hold no quotes or slashes, so the scan runs over the raw text.
    Both contexts escape quotes, backslashes and line breaks, so a wrong guess
    can only leave a "/" unescaped in a string literal, where it is harmless.
    """
    found = []
    state = None  # None, '"' (string) or "/" (regex)
    escaped = False
    index = 0
    matches = {m.start(): m.end() for m in TOKEN_RE.finditer(text)}
    while index < len(text):
        if index in matches:
            found.append(state == "/")
            index = matches[index]
            escaped = False
            continue
        char = text[index]
        if escaped:
            escaped = False
        elif char == "\\" and state is not None:
            escaped = True
        elif state is None and char in ('"', "/"):
            state = char
        elif char == state:
            state = None
        index += 1
    return found


def _restore_udm_query(redactor: Redactor, value: Any) -> Any:
    """Restore placeholders in a UDM query, escaping each for where it sits."""
    if not isinstance(value, str):
        return redactor.restore(value, escape_udm_string)
    # restore() replaces placeholders left to right, so the n-th call to the
    # escape function is for the n-th placeholder.
    contexts = iter(_in_regex_literal(value))
    return redactor.restore(
        value, lambda real: escape_udm_string(real, regex=next(contexts))
    )


def _is_tenant_key(key: str) -> bool:
    """Whether key names a tenant argument, in any spelling (projectId, project_id)."""
    return re.sub(r"[-_]", "", key).lower() in _TENANT_NORMAL_FORMS


def _tenant_arguments(tool: types.Tool, tenant: dict[str, str]) -> dict[str, str]:
    """The tenant arguments to send to one tool, under the names its schema declares."""
    declared = (tool.inputSchema or {}).get("properties") or {}
    arguments: dict[str, str] = {}
    for field_name, value in tenant.items():
        forms = _TENANT_KEY_FORMS.get(field_name, (field_name,))
        keys = [key for key in forms if key in declared]
        if not keys:
            logger.warning(
                "%s declares no %s argument, so none is sent", tool.name, field_name
            )
        arguments.update(dict.fromkeys(keys, value))
    return arguments


_JSON = json.JSONDecoder()
# A '{' or '[' that can start JSON: the object or array is empty, or it opens
# with a string, number, literal or nested value. Brackets in prose ("{ x",
# "[ERROR]") are not tried, so they do not use up the attempts below.
_JSON_START_RE = re.compile(r'\{\s*["}]|\[\s*[\[{"\]\d\-tfn]')
# Failed parses allowed in one text. Parsed fragments do not count.
_MAX_FRAGMENT_ATTEMPTS = 200


def _json_documents(text: str) -> list[Any] | None:
    """The JSON objects or arrays in text if it is nothing else (NDJSON), else None."""
    documents: list[Any] = []
    index = 0
    while True:
        while index < len(text) and text[index].isspace():
            index += 1
        if index == len(text):
            return documents or None
        try:
            document, index = _JSON.raw_decode(text, index)
        except (ValueError, RecursionError):
            return None
        if not isinstance(document, dict | list):
            return None
        documents.append(document)


def _json_fragments(text: str) -> list[Any]:
    """JSON objects or arrays embedded in other text, such as an error prefix."""
    fragments: list[Any] = []
    index = 0
    failures = 0
    while failures < _MAX_FRAGMENT_ATTEMPTS:
        match = _JSON_START_RE.search(text, index)
        if match is None:
            break
        try:
            fragment, index = _JSON.raw_decode(text, match.start())
        except (ValueError, RecursionError):
            failures += 1
            index = match.start() + 1
            continue
        fragments.append(fragment)
    return fragments


def _embedded_json(value: Any, depth: int = 3) -> list[Any]:
    """JSON found inside the string values of value, such as an error field.

    JSON inside a string inside JSON is followed to the given depth.
    """
    fragments: list[Any] = []
    if depth <= 0:
        return fragments
    for text in _strings(value):
        found = _json_fragments(text)
        fragments += found
        fragments += _embedded_json(found, depth - 1)
    return fragments


def _parse_text(text: str) -> tuple[Any, list[Any]]:
    """Parse one text item of a result: the value to show, and JSON found inside text.

    The value is the parsed JSON if the whole text is JSON, a list of values if
    it is several JSON documents (NDJSON), and otherwise the text itself. In
    the last case the second item lists JSON embedded in the text, so that
    names in it are still learned.
    """
    try:
        return json.loads(text), []
    except ValueError:
        pass
    documents = _json_documents(text)
    if documents is not None:
        return documents, []
    return text, _json_fragments(text)


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


class Gateway:
    """Applies the allowlist, redaction and result checks to every call."""

    def __init__(
        self,
        upstreams: list[Upstream],
        redactor: Redactor,
        *,
        map_path: Path | None = None,
        max_result_chars: int = 24_000,
        max_gti_lookups: int = 25,
        call_timeout: float = 120.0,
    ) -> None:
        self._upstreams = upstreams
        self._redactor = redactor
        self._map_path = map_path
        self._max_result_chars = max_result_chars
        self._max_gti_lookups = max_gti_lookups
        self._call_timeout = call_timeout
        self._tools: dict[str, tuple[Upstream, types.Tool]] = {}
        # Tenant arguments to send, under the names each tool declares.
        self._tenant_args: dict[str, dict[str, str]] = {}
        # Cached answers are kept unredacted and redacted again on every replay,
        # because names learned since the first call must be hidden too.
        self._cache: dict[str, tuple[Status, Any, list[Any]]] = {}
        self._in_flight: dict[str, asyncio.Task[types.CallToolResult]] = {}
        self._gti_lookups = 0
        self._gti_stopped = False
        self._saved_size = -1
        self._save_lock = asyncio.Lock()

    async def load_tools(self) -> None:
        """Discover upstream tools and keep the allowlisted ones.

        Raises MissingToolsError before any model call if a required tool is absent.
        """
        missing = []
        for upstream in self._upstreams:
            listed: list[types.Tool] = []
            cursor = None
            while True:
                params = types.PaginatedRequestParams(cursor=cursor) if cursor else None
                page = await upstream.session.list_tools(params=params)
                listed.extend(page.tools)
                cursor = page.nextCursor
                if not cursor:
                    break
            allowed = {
                tool.name: tool
                for tool in listed
                if tool.name in ALLOWED_TOOLS[upstream.name]
            }
            missing += [
                f"{upstream.name}:{name}"
                for name in sorted(REQUIRED_TOOLS[upstream.name] - allowed.keys())
            ]
            for tool in allowed.values():
                public = self._public_tool(upstream, tool)
                if self._redactor.find_leaks(public.model_dump()):
                    raise RuntimeError(
                        f"The definition of {tool.name} failed the leak check"
                    )
                self._tools[tool.name] = (upstream, public)
                self._tenant_args[tool.name] = _tenant_arguments(tool, upstream.tenant)
        if missing:
            raise MissingToolsError(missing)

    def _public_tool(self, upstream: Upstream, tool: types.Tool) -> types.Tool:
        schema = copy.deepcopy(tool.inputSchema)
        if upstream.tenant:
            properties = schema.get("properties", {})
            for name in [key for key in properties if _is_tenant_key(key)]:
                del properties[name]
            if "required" in schema:
                schema["required"] = [
                    name for name in schema["required"] if not _is_tenant_key(name)
                ]
        # No outputSchema: results reach the agent only as redacted text.
        # Definitions are read before any call, so they are redacted without
        # touching the live map: an example such as "user@example.com" must
        # not teach the map that "user" is a username.
        return types.Tool(
            name=tool.name,
            description=self._redactor.redact_definition(tool.description or ""),
            inputSchema=self._redactor.redact_definition(schema),
        )

    def list_tools(self) -> list[types.Tool]:
        return [tool for _, tool in self._tools.values()]

    async def call_tool(
        self, name: str, arguments: dict[str, Any] | None
    ) -> types.CallToolResult:
        try:
            return await self._call(name, arguments or {})
        except Exception:
            # The exception text may hold real values, so it goes to the local log only.
            logger.exception("Gateway failure in %s", name)
            return self._wrap(
                Status.UPSTREAM_ERROR, "The gateway failed while handling this call."
            )

    async def _call(self, name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        entry = self._tools.get(name)
        if entry is None:
            return self._wrap(Status.DENIED, f"{name!r} is not an available tool.")
        upstream, _ = entry

        if upstream.tenant:
            # The agent never chooses the tenant, whatever the spelling.
            ignored = [key for key in arguments if _is_tenant_key(key)]
            if ignored:
                logger.warning("Ignored tenant arguments %s for %s", ignored, name)
                arguments = {k: v for k, v in arguments.items() if k not in ignored}

        if upstream.name == GTI and any(
            match.group(1) in (USER, SVC)
            for text in _strings(arguments)
            for match in TOKEN_RE.finditer(text)
        ):
            return self._wrap(Status.SKIPPED, "Usernames are not sent to VirusTotal.")
        try:
            real_args = {
                key: (
                    _restore_udm_query(self._redactor, value)
                    if (name, key) in UDM_QUERY_ARGS
                    else self._redactor.restore(value)
                )
                for key, value in arguments.items()
            }
        except PlaceholderError as error:
            return self._wrap(Status.UNRESOLVED_PLACEHOLDER, str(error))

        cache_key = json.dumps([name, real_args], sort_keys=True, default=str)
        if cache_key in self._cache:
            status, payload, hints = self._cache[cache_key]
            return (await self._finish(status, payload, hints))[0]
        # Identical calls made at the same time share one upstream request.
        if cache_key not in self._in_flight:
            task = asyncio.ensure_future(
                self._call_upstream(upstream, name, real_args, cache_key)
            )
            self._in_flight[cache_key] = task
            task.add_done_callback(lambda done: self._forget(cache_key, done))
        return await asyncio.shield(self._in_flight[cache_key])

    def _forget(self, cache_key: str, task: asyncio.Task) -> None:
        """Drop a finished request, whether or not any caller is still waiting.

        A caller that is cancelled while it waits leaves the request running; if
        the request then failed, a later retry must call upstream again.
        """
        if self._in_flight.get(cache_key) is task:
            del self._in_flight[cache_key]
        if not task.cancelled():
            task.exception()  # marks it as retrieved; call_tool reports failures

    async def _call_upstream(
        self, upstream: Upstream, name: str, real_args: dict[str, Any], cache_key: str
    ) -> types.CallToolResult:
        if upstream.name == GTI:
            reason = self._gti_skip_reason(real_args)
            if reason:
                return self._wrap(Status.SKIPPED, reason)
            self._gti_lookups += 1

        async with upstream.limit:
            # Checked again: a quota error may have arrived while this call waited.
            if upstream.name == GTI and self._gti_stopped:
                return self._wrap(
                    Status.SKIPPED,
                    "GTI lookups are stopped for this run after a quota error.",
                )
            try:
                upstream_result = await asyncio.wait_for(
                    upstream.session.call_tool(
                        name, {**real_args, **self._tenant_args.get(name, {})}
                    ),
                    self._call_timeout,
                )
            except TimeoutError:
                status, payload, hints = (
                    Status.UPSTREAM_ERROR,
                    {"error": f"No answer within {self._call_timeout:g} seconds."},
                    [],
                )
            except Exception as error:  # noqa: BLE001 - any upstream failure becomes a status
                logger.warning("%s failed upstream: %s", name, error)
                status, payload = classify_error(str(error)), {"error": str(error)}
                hints = _json_fragments(str(error))
                # A failure of the call itself never means the record is missing.
                if status == Status.NOT_FOUND:
                    status = Status.UPSTREAM_ERROR
            else:
                status, payload, hints = self._classify(upstream_result)

        if status == Status.QUOTA and upstream.name == GTI:
            self._gti_stopped = True
        result, shown = await self._finish(status, payload, hints)
        if status in ANSWER_STATUSES and shown:
            self._cache[cache_key] = (status, payload, hints)
        return result

    def _gti_skip_reason(self, real_args: dict[str, Any]) -> str | None:
        if self._gti_stopped:
            return "GTI lookups are stopped for this run after a quota error."
        if self._gti_lookups >= self._max_gti_lookups:
            return f"The limit of {self._max_gti_lookups} GTI lookups for this run was reached."
        for text in _strings(real_args):
            if any(is_internal_ip(ip) for ip in ips_in(text)):
                return "Internal addresses are not sent to VirusTotal."
        return None

    @staticmethod
    def _classify(result: types.CallToolResult) -> tuple[Status, Any, list[Any]]:
        """Return the status, the payload, and JSON found inside plain text.

        Each text item is parsed on its own: a result that streams several JSON
        chunks, or an error text that carries JSON after a prefix, would not
        parse as one document, and its user fields would never be read.
        """
        texts = [
            item.text for item in result.content if isinstance(item, types.TextContent)
        ]
        if not texts and result.structuredContent is None and result.content:
            return (
                Status.UPSTREAM_ERROR,
                {
                    "error": "The tool returned only non-text content, which is not shown."
                },
                [],
            )
        hints: list[Any] = []
        items: list[Any] = []
        for text in texts:
            value, found = _parse_text(text)
            items.append(value)
            hints += found
        if not texts:
            items = [
                result.structuredContent if result.structuredContent is not None else ""
            ]
        payload = items[0] if len(items) == 1 else items
        if result.isError:
            return classify_error(json.dumps(payload, default=str)), payload, hints
        # GTI reports API errors as ordinary results with an "error" key.
        for item in items:
            if isinstance(item, dict) and item.get("error") not in (None, "", [], {}):
                return (
                    classify_error(json.dumps(item["error"], default=str)),
                    payload,
                    hints,
                )
        if all(_is_empty(item) for item in items):
            return Status.EMPTY, payload, hints
        return Status.OK, payload, hints

    async def _finish(
        self, status: Status, payload: Any, hints: list[Any]
    ) -> tuple[types.CallToolResult, bool]:
        """Redact an upstream payload, check it for leaks, save the map, and wrap it.

        Also used to replay a cached payload, so a name learned since the first
        call is hidden from the replay too. The second item tells whether the
        payload was shown to the agent.
        """
        try:
            # JSON inside plain text is read first, so its names are learned
            # before the text is redacted.
            hints = hints + _embedded_json(payload)
            if hints:
                self._redactor.redact(hints)
            redacted = _hide_project_numbers(self._redactor.redact(payload))
            leaks = self._redactor.find_leaks(redacted)
        except Exception:
            logger.exception("Redaction failed")
            return (
                self._wrap(
                    Status.REDACTION_ERROR,
                    "The result was withheld because redaction failed.",
                ),
                False,
            )
        if leaks:
            logger.error(
                "Withheld a result that failed the leak check: %s", sorted(set(leaks))
            )
            return (
                self._wrap(
                    Status.REDACTION_ERROR,
                    "The result was withheld because it failed the leak check.",
                ),
                False,
            )
        try:
            await self._save_map()
        except (OSError, ValueError):
            # Without the map on disk the report could never be revealed.
            logger.exception("Could not save the token map")
            return (
                self._wrap(
                    Status.REDACTION_ERROR,
                    "The result was withheld because the token map could not be saved.",
                ),
                False,
            )
        return self._wrap(status, redacted), True

    def _wrap(self, status: Status, body: Any) -> types.CallToolResult:
        """Wrap a body that is already safe to show the agent.

        The text is always valid JSON that starts with the status. A body over
        the size limit is cut as text, never in the middle of a placeholder,
        and reported with "truncated" and "original_length".
        """
        key = "result" if status in ANSWER_STATUSES else "error"
        text = json.dumps(
            {"status": status.value, key: body}, ensure_ascii=False, default=str
        )
        if len(text) > self._max_result_chars:
            text = self._truncated(status, key, body)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=text)],
            isError=status not in ANSWER_STATUSES,
        )

    def _truncated(self, status: Status, key: str, body: Any) -> str:
        body_text = (
            body
            if isinstance(body, str)
            else json.dumps(body, ensure_ascii=False, default=str)
        )

        def envelope(shown: str) -> str:
            return json.dumps(
                {
                    "status": status.value,
                    "truncated": True,
                    "original_length": len(body_text),
                    key: shown,
                },
                ensure_ascii=False,
            )

        # The longest prefix that fits, found by bisection because escaping
        # makes the encoded length depend on the characters.
        low, high = 0, len(body_text)
        while low < high:
            middle = (low + high + 1) // 2
            if len(envelope(body_text[:middle])) <= self._max_result_chars:
                low = middle
            else:
                high = middle - 1
        shown = body_text[:low]
        # Never end inside a placeholder such as [[USER_00.
        while match := _OPEN_PLACEHOLDER_RE.search(shown):
            shown = shown[: match.start()]
        return envelope(shown)

    async def _save_map(self) -> None:
        """Write the map before the agent sees any placeholder that is not in the file.

        The write blocks, so it runs in a thread. The map is copied first, on
        the event loop, because other calls keep adding to it meanwhile.
        """
        if self._map_path is None:
            return
        async with self._save_lock:
            size = len(self._redactor.map)
            if size == self._saved_size:
                return
            snapshot = self._redactor.map.to_dict()
            await asyncio.to_thread(self._write_map, snapshot, self._map_path)
            self._saved_size = size

    @staticmethod
    def _write_map(snapshot: dict[str, Any], path: Path) -> None:
        TokenMap.from_dict(snapshot).save(path)


def _hide_project_numbers(value: Any) -> Any:
    """Replace the numeric project number in Chronicle resource names."""
    if isinstance(value, str):
        return _PROJECT_NUMBER_RE.sub("projects/[project]", value)
    if isinstance(value, dict):
        return {
            _hide_project_numbers(k): _hide_project_numbers(v) for k, v in value.items()
        }
    if isinstance(value, list):
        return [_hide_project_numbers(item) for item in value]
    return value


def build_server(gateway: Gateway) -> Server:
    server = Server("secops-redacting-gateway")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return gateway.list_tools()

    # Upstream schemas may constrain values (for example an IP pattern) that
    # a placeholder would fail, so validation happens upstream on real values.
    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        return await gateway.call_tool(name, arguments)

    return server


# Configuration, upstream connections and the command line.


@dataclass(frozen=True)
class Problem:
    code: str
    fix: str


@dataclass(frozen=True)
class Config:
    project_id: str
    customer_id: str
    region: str
    vt_apikey: str
    gti_command: list[str]

    @classmethod
    def from_env(cls, env: dict[str, str]) -> "Config":
        command = env.get("GTI_MCP_COMMAND")
        try:
            gti_command = shlex.split(command) if command else DEFAULT_GTI_COMMAND
        except ValueError:
            gti_command = []
        return cls(
            project_id=env.get("CHRONICLE_PROJECT_ID", ""),
            customer_id=env.get("CHRONICLE_CUSTOMER_ID", ""),
            region=env.get("CHRONICLE_REGION", ""),
            vt_apikey=env.get("VT_APIKEY", ""),
            gti_command=gti_command,
        )

    @property
    def chronicle_url(self) -> str:
        """The published endpoint, which covers us, eu, europe and the single regions.

        The region is checked here as well as in problems(), so no caller can
        send the token to a host of its own choosing.
        """
        if not _REGION_RE.fullmatch(self.region):
            raise ValueError("CHRONICLE_REGION is not a valid region name.")
        return f"https://{self.region}-chronicle.googleapis.com/mcp"

    @property
    def chronicle_host(self) -> str:
        return urlsplit(self.chronicle_url).hostname or ""

    @property
    def tenant_labels(self) -> dict[str, str]:
        """Tenant IDs and the labels that replace them in results."""
        return {self.project_id: "[project]", self.customer_id: "[customer]"}

    def problems(self, use_gti: bool) -> list[Problem]:
        found = [
            Problem("ENV_MISSING", f"Set {name}.")
            for name, value in (
                ("CHRONICLE_PROJECT_ID", self.project_id),
                ("CHRONICLE_CUSTOMER_ID", self.customer_id),
                ("CHRONICLE_REGION", self.region),
            )
            if not value
        ]
        # The region becomes part of the host name the token is sent to.
        if self.region and not _REGION_RE.fullmatch(self.region):
            found.append(
                Problem(
                    "REGION_INVALID",
                    "CHRONICLE_REGION may contain only a-z, 0-9 and '-', "
                    "and may not start or end with '-'.",
                )
            )
        if use_gti and not self.vt_apikey:
            found.append(
                Problem("VT_APIKEY_MISSING", "Set VT_APIKEY, or run with --no-gti.")
            )
        if use_gti and not self.gti_command:
            found.append(
                Problem(
                    "GTI_COMMAND_INVALID", "GTI_MCP_COMMAND is empty or badly quoted."
                )
            )
        elif use_gti and shutil.which(self.gti_command[0]) is None:
            found.append(
                Problem(
                    "GTI_COMMAND_NOT_FOUND",
                    f"Install {self.gti_command[0]!r}, or set GTI_MCP_COMMAND.",
                )
            )
        return found


def map_problems(map_path: Path) -> list[Problem]:
    """Each run gets a new map; an existing one belongs to another run."""
    if not map_path.parent.is_dir():
        return [Problem("MAP_DIR_MISSING", f"Create {map_path.parent} first.")]
    if map_path.exists():
        return [
            Problem("MAP_EXISTS", f"{map_path} belongs to another run; use a new path.")
        ]
    return []


async def connect_chronicle(
    stack: contextlib.AsyncExitStack, config: Config, transport: GoogleAuthTransport
) -> Upstream:
    # Redirects are never followed: a redirect could carry the token elsewhere.
    http_client = await stack.enter_async_context(
        httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(30.0, read=300.0),
            follow_redirects=False,
        )
    )
    read, write, _ = await stack.enter_async_context(
        streamable_http_client(config.chronicle_url, http_client=http_client)
    )
    session = await stack.enter_async_context(ClientSession(read, write))
    await session.initialize()
    tenant = dict(
        zip(TENANT_ARGS, (config.project_id, config.customer_id, config.region))
    )
    return Upstream(CHRONICLE, session, tenant=tenant, concurrency=4)


# Variables the GTI server needs to reach VirusTotal through a corporate proxy
# and TLS inspection. Nothing else is passed on from this process.
GTI_PASSTHROUGH_ENV = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "all_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
)


def gti_env(config: Config, environ: Mapping[str, str]) -> dict[str, str]:
    """The environment of the GTI subprocess: its API key, proxy and CA settings."""
    env = {name: environ[name] for name in GTI_PASSTHROUGH_ENV if environ.get(name)}
    env["VT_APIKEY"] = config.vt_apikey
    return env


async def connect_gti(
    stack: contextlib.AsyncExitStack, config: Config, errlog: Any
) -> Upstream:
    # On Linux and macOS, stdio_client passes only PATH, HOME, USER, SHELL,
    # TERM and LOGNAME from this process, plus the variables given here.
    params = StdioServerParameters(
        command=config.gti_command[0],
        args=config.gti_command[1:],
        env=gti_env(config, os.environ),
    )
    # GTI logs looked-up values to stderr, so stderr goes to the local log only.
    read, write = await stack.enter_async_context(stdio_client(params, errlog=errlog))
    session = await stack.enter_async_context(ClientSession(read, write))
    await session.initialize()
    return Upstream(GTI, session, concurrency=2)


def open_private(path: Path):
    """Open a log for appending, readable by the owner only, even if it already exists."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    os.fchmod(fd, 0o600)
    return os.fdopen(fd, "a", encoding="utf-8")


async def serve(
    config: Config, map_path: Path, log_path: Path, use_gti: bool, run_id: str
) -> None:
    with open_private(log_path) as log_file:
        handler = logging.StreamHandler(log_file)
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        root = logging.getLogger()
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        try:
            await _serve(config, map_path, use_gti, run_id, log_file)
        finally:
            # The file is closed next, so the log must stop writing to it.
            root.removeHandler(handler)


async def _serve(
    config: Config, map_path: Path, use_gti: bool, run_id: str, log_file: Any
) -> None:
    redactor = Redactor(TokenMap(run_id=run_id), secrets=config.tenant_labels)
    async with contextlib.AsyncExitStack() as stack:
        upstreams = [
            await connect_chronicle(
                stack,
                config,
                GoogleAuthTransport.from_adc(config.project_id, config.chronicle_host),
            )
        ]
        if use_gti:
            upstreams.append(await connect_gti(stack, config, log_file))
        gateway = Gateway(upstreams, redactor, map_path=map_path)
        await gateway.load_tools()
        server = build_server(gateway)
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())


async def run_check(config: Config, use_gti: bool, log_path: Path) -> list[Problem]:
    """Check the setup without making any model call."""
    problems = config.problems(use_gti)
    if problems:
        return problems
    try:
        transport = GoogleAuthTransport.from_adc(
            config.project_id, config.chronicle_host
        )
        await asyncio.to_thread(transport.refresh)
    except Exception:  # noqa: BLE001 - preflight reports any failure as a named problem
        return [Problem("ADC_FAILED", "Run `gcloud auth application-default login`.")]
    found: list[Problem] = []
    with open_private(log_path) as log_file:
        try:
            async with contextlib.AsyncExitStack() as stack:
                try:
                    upstreams = [await connect_chronicle(stack, config, transport)]
                except Exception:  # noqa: BLE001
                    found.append(
                        Problem(
                            "CHRONICLE_UNREACHABLE",
                            "Check CHRONICLE_REGION, that the Chronicle MCP service is enabled, "
                            "and that you have roles/mcp.toolUser.",
                        )
                    )
                    return found
                if use_gti:
                    try:
                        upstreams.append(await connect_gti(stack, config, log_file))
                    except Exception:  # noqa: BLE001
                        found.append(
                            Problem(
                                "GTI_START_FAILED",
                                f"See {log_path} for the GTI server's error output.",
                            )
                        )
                        return found
                try:
                    await Gateway(upstreams, Redactor(TokenMap())).load_tools()
                except MissingToolsError as error:
                    found.append(
                        Problem(
                            "TOOLS_MISSING",
                            f"{error}. Check the upstream server versions.",
                        )
                    )
        except Exception:  # noqa: BLE001 - connection errors can surface when the stack closes
            if not found:
                found.append(
                    Problem(
                        "CHRONICLE_UNREACHABLE",
                        "The connection failed while closing; see the log.",
                    )
                )
    return found


# Exit codes.
EXIT_OK, EXIT_PROBLEMS = 0, 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Local redacting MCP gateway for Google SecOps."
    )
    parser.add_argument(
        "--map",
        type=Path,
        help="New token map file for this run (written with mode 0600).",
    )
    parser.add_argument(
        "--log",
        type=Path,
        help="Local log with real values (default: next to the map).",
    )
    parser.add_argument(
        "--run-id", default="", help="Run ID recorded in the token map."
    )
    parser.add_argument(
        "--no-gti", action="store_true", help="Do not start the GTI server."
    )
    parser.add_argument(
        "--check", action="store_true", help="Check the setup and exit."
    )
    args = parser.parse_args(argv)
    config = Config.from_env(dict(os.environ))
    use_gti = not args.no_gti

    # stdout carries the MCP protocol, so messages for people go to stderr.
    if args.check:
        log_path = args.log or Path.home() / ".secops-gateway-check.log"
        problems = asyncio.run(run_check(config, use_gti, log_path))
        if not problems:
            print(
                "OK: credentials, Chronicle tools"
                + (" and GTI" if use_gti else "")
                + " are ready.",
                file=sys.stderr,
            )
    else:
        if args.map is None:
            parser.error("--map is required unless --check is given")
        problems = config.problems(use_gti) + map_problems(args.map)
        if not problems:
            asyncio.run(
                serve(
                    config,
                    args.map,
                    args.log or args.map.with_name("gateway.log"),
                    use_gti,
                    args.run_id,
                )
            )
            return EXIT_OK
    for problem in problems:
        print(f"{problem.code}: {problem.fix}", file=sys.stderr)
    return EXIT_PROBLEMS if problems else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

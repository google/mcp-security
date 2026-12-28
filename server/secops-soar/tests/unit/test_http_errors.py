# Copyright 2025 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""HTTP errors and transport failures from SOAR must reach the caller as
errors, never as a plain None that reads as an empty successful result."""

import asyncio
import json
import socket
from collections.abc import AsyncIterator

import aiohttp
import pytest
import pytest_asyncio
from aiohttp import web
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from yarl import URL

from secops_soar_mcp import bindings, case_management
from secops_soar_mcp.http_client import HttpClient, SoarApiError, _origin
from secops_soar_mcp.marketplace import carbonblackdefense

CASES = "/api/1p/external/v1/cases"
INSTANCES = "/api/1p/external/v1/integrations/CBDefense/integrationInstances"
EXECUTE = "/api/external/v1/cases/ExecuteManualAction"


def _app(routes: dict) -> web.Application:
    """Each route maps to a fixed response or to a handler coroutine."""
    app = web.Application()
    for (method, path), response in routes.items():
        if callable(response):
            app.router.add_route(method, path, response)
            continue

        async def handler(
            _request: web.Request, response: web.Response = response
        ) -> web.Response:
            return response

        app.router.add_route(method, path, handler)
    return app


@pytest_asyncio.fixture
async def serve() -> AsyncIterator:
    """Starts a local SOAR stand-in and returns an HttpClient pointed at it."""
    runners: list[web.AppRunner] = []
    clients: list[HttpClient] = []

    async def start(routes, app_key: str | None = "test-app-key") -> HttpClient:
        runner = web.AppRunner(_app(routes))
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        runners.append(runner)
        port = site._server.sockets[0].getsockname()[1]
        client = HttpClient(f"http://127.0.0.1:{port}", app_key)
        clients.append(client)
        return client

    yield start
    for client in clients:
        await client.close()
    for runner in runners:
        await runner.cleanup()


def _json(status: int, body: dict) -> web.Response:
    return web.json_response(body, status=status)


class _StubHeaders:
    def __init__(self, items: list[tuple[str, str]]) -> None:
        self._items = items

    def getall(self, key: str, default=()):
        key_lower = key.lower()
        values = [value for name, value in self._items if name.lower() == key_lower]
        return values or default


class _StubRedirectContent:
    def __init__(self, body: bytes) -> None:
        self._body = body

    async def read(self) -> bytes:
        return self._body


class _StubRedirectResponse:
    def __init__(
        self,
        status: int,
        url: str | URL,
        headers: list[tuple[str, str]] | None = None,
        body: bytes = b'{"ok": true}',
    ) -> None:
        self.status = status
        self.url = URL(url)
        self.headers = _StubHeaders(headers or [])
        self.content = _StubRedirectContent(body)
        self.charset = "utf-8"

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    def raise_for_status(self) -> None:
        return None


class _StubRedirectSession:
    def __init__(self, responses: list[_StubRedirectResponse]) -> None:
        self._responses = list(responses)
        self.urls: list[str | URL] = []

    def get(self, url: str | URL, **_kwargs) -> _StubRedirectResponse:
        self.urls.append(url)
        return self._responses.pop(0)

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["get", "post", "patch"])
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("change", ["port", "host", "protocol_relative"])
async def test_cross_origin_redirect_does_not_send_app_key(
    serve, monkeypatch, method, status, change
):
    # Everything stays on 127.0.0.1, so no loopback alias is needed (macOS).
    # "port": a second server on another port. "host" / "protocol_relative":
    # the same server and port, reached as localhost instead of 127.0.0.1.
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    received = []

    async def destination(request: web.Request) -> web.Response:
        received.append(request.headers.get("AppKey"))
        return _json(200, {"ok": True})

    other = await serve({("*", "/destination"): destination})
    locations = {}

    async def redirect(_request: web.Request) -> web.Response:
        return web.Response(status=status, headers={"Location": locations[change]})

    client = await serve(
        {(method.upper(), CASES): redirect, ("*", "/destination"): destination}
    )
    client_port = URL(client.base_url).port
    locations["port"] = other.base_url + "/destination"
    locations["host"] = f"http://localhost:{client_port}/destination"
    locations["protocol_relative"] = f"//localhost:{client_port}/destination"

    with pytest.raises(SoarApiError, match="cross-origin redirect to http://") as exc:
        if method == "get":
            await client.get(CASES)
        else:
            await getattr(client, method)(CASES, req={"comment": "ok"})

    assert received == []
    assert ("outcome is unknown" in str(exc.value)) is (method != "get")


@pytest.mark.asyncio
@pytest.mark.parametrize("app_key", ["", None])
async def test_unauthenticated_cross_origin_redirect_is_refused(
    serve, monkeypatch, app_key
):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    received = []

    async def destination(request: web.Request) -> web.Response:
        received.append(request.path)
        return _json(200, {"ok": True})

    other = await serve({("GET", "/destination"): destination})
    client = await serve(
        {
            ("GET", CASES): web.Response(
                status=302,
                headers={"Location": other.base_url + "/destination"},
            )
        },
        app_key=app_key,
    )

    with pytest.raises(SoarApiError, match="cross-origin redirect to http://"):
        await client.get(CASES)

    assert received == []


@pytest.mark.parametrize(
    "a, b, same",
    [
        ("https://soar.example.com:443/api/x", "https://soar.example.com/api/y", True),
        ("http://soar.example.com:80/x", "http://soar.example.com/y", True),
        ("https://SOAR.example.com/x", "https://soar.example.com/y", True),
        ("http://soar.example.com/x", "https://soar.example.com/x", False),
        ("https://soar.example.com/x", "https://soar.example.com:8443/x", False),
        ("https://soar.example.com/x", "https://evil.example.com/x", False),
    ],
)
def test_origin_treats_explicit_default_port_as_same(a, b, same):
    assert (_origin(URL(a)) == _origin(URL(b))) is same


@pytest.mark.asyncio
async def test_malformed_location_raises_soar_api_error(serve):
    client = await serve(
        {
            ("GET", CASES): web.Response(
                status=302, headers={"Location": "http://[::1"}
            )
        }
    )

    with pytest.raises(SoarApiError, match=f"GET {CASES} .*invalid Location"):
        await client.get(CASES)


@pytest.mark.asyncio
async def test_https_upgrade_redirect_names_target_origin_only(serve):
    client = await serve(
        {
            ("GET", CASES): web.Response(
                status=301,
                headers={
                    "Location": "https://user:pw@127.0.0.1/secret/path?token=abc"
                },
            )
        }
    )

    with pytest.raises(SoarApiError) as excinfo:
        await client.get(CASES)

    message = str(excinfo.value)
    assert "https://127.0.0.1:443" in message
    assert "SOAR_URL" in message
    for leaked in ("user", "pw", "secret", "token", "abc"):
        assert leaked not in message


@pytest.mark.asyncio
async def test_same_host_redirect_keeps_app_key_and_drops_params(serve):
    async def destination(request: web.Request) -> web.Response:
        assert request.headers.get("AppKey") == "test-app-key"
        assert request.query_string == ""
        return _json(200, {"ok": True})

    client = await serve(
        {
            ("GET", CASES): web.Response(
                status=302, headers={"Location": "/destination"}
            ),
            ("GET", "/destination"): destination,
        }
    )

    assert await client.get(CASES, params={"pageToken": "secret-token"}) == {"ok": True}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method, status, expected_method, expect_body",
    [
        ("post", 301, "GET", False),
        ("post", 302, "GET", False),
        ("post", 303, "GET", False),
        ("post", 307, "POST", True),
        ("post", 308, "POST", True),
        ("patch", 301, "PATCH", True),
        ("patch", 302, "PATCH", True),
        ("patch", 303, "GET", False),
        ("patch", 307, "PATCH", True),
        ("patch", 308, "PATCH", True),
    ],
)
async def test_same_host_write_redirect_keeps_aiohttp_method_rules(
    serve, method, status, expected_method, expect_body
):
    async def destination(request: web.Request) -> web.Response:
        assert request.headers.get("AppKey") == "test-app-key"
        assert request.method == expected_method
        if expect_body:
            assert await request.json() == {"comment": "ok"}
        else:
            assert await request.read() == b""
        return _json(200, {"ok": True})

    client = await serve(
        {
            (method.upper(), CASES): web.Response(
                status=status, headers={"Location": "/destination"}
            ),
            ("*", "/destination"): destination,
        }
    )

    assert await getattr(client, method)(CASES, req={"comment": "ok"}) == {"ok": True}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "base_url, location, expected_target",
    [
        (
            "https://soar.example.com:443",
            "https://soar.example.com/next",
            "https://soar.example.com/next",
        ),
        (
            "https://soar.example.com",
            "https://soar.example.com:443/next",
            "https://soar.example.com/next",
        ),
        (
            "http://soar.example.com:80",
            "http://soar.example.com/next",
            "http://soar.example.com/next",
        ),
        (
            "https://soar.example.com",
            "HTTPS://SOAR.EXAMPLE.COM/next",
            "https://soar.example.com/next",
        ),
        (
            "https://[::1]:443",
            "https://[0:0::1]/next",
            "https://[::1]/next",
        ),
    ],
)
async def test_same_origin_redirect_normalizes_default_ports_and_hosts(
    base_url, location, expected_target
):
    client = HttpClient(base_url, "test-app-key")
    session = _StubRedirectSession(
        [
            _StubRedirectResponse(302, base_url + CASES, [("Location", location)]),
            _StubRedirectResponse(200, expected_target),
        ]
    )
    client._session = session
    try:
        assert await client.get(CASES) == {"ok": True}
    finally:
        await client.close()

    assert len(session.urls) == 2
    assert isinstance(session.urls[1], URL)
    assert str(session.urls[1]) == expected_target


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "base_url, location, expected_origin",
    [
        (
            "https://soar.example.com",
            "http://soar.example.com/next",
            "http://soar.example.com:80",
        ),
        (
            "http://soar.example.com",
            "https://soar.example.com/next",
            "https://soar.example.com:443",
        ),
        (
            "https://soar.example.com",
            "https://soar.example.com@other.example/next",
            "https://other.example:443",
        ),
        (
            "https://soar.example.com",
            "https://[::1]:8443/next",
            "https://[::1]:8443",
        ),
    ],
)
async def test_cross_origin_redirect_formats_target_origin_only(
    base_url, location, expected_origin
):
    client = HttpClient(base_url, "test-app-key")
    session = _StubRedirectSession(
        [_StubRedirectResponse(302, base_url + CASES, [("Location", location)])]
    )
    client._session = session
    try:
        with pytest.raises(SoarApiError) as exc_info:
            await client.get(CASES)
    finally:
        await client.close()

    message = str(exc_info.value)
    assert f"cross-origin redirect to {expected_origin};" in message
    assert "soar.example.com@" not in message
    assert len(session.urls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "location",
    [
        "http://user:pass@127.0.0.1:8080/destination",
        "http://:pass@127.0.0.1:8080/destination",
        "http://[::1",
        "http://127.0.0.1:99999/destination",
        "http://127.0.0.1:0/destination",
        "https://soar.example.com:0/destination",
        "http://127.0.0.1:8080/dest\x00",
        "http://127.0.0.1:8080/dest\tmore",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://127.0.0.1:8080/destination",
        "http://",
        "http:/destination",
        "http:destination",
        "https://",
        "https://soar.example.com\uff0f@other.example/destination",
        "https://other.example\\@soar.example.com/destination",
    ],
)
async def test_invalid_redirect_location_fails_closed_as_soar_api_error(location):
    base_url = (
        "https://soar.example.com"
        if location.startswith("https://")
        else "http://127.0.0.1:8080"
    )
    client = HttpClient(base_url, "test-app-key")
    session = _StubRedirectSession(
        [_StubRedirectResponse(302, base_url + CASES, [("Location", location)])]
    )
    client._session = session
    try:
        with pytest.raises(SoarApiError, match="invalid Location") as exc_info:
            await client.get(CASES)
    finally:
        await client.close()

    message = str(exc_info.value)
    assert len(session.urls) == 1
    assert location not in message
    assert "soar.example.com" not in message
    assert "other.example" not in message
    assert "None" not in message


@pytest.mark.asyncio
async def test_same_origin_userinfo_redirect_does_not_inject_basic_auth(serve):
    received = []

    async def destination(request: web.Request) -> web.Response:
        received.append(request.headers.get("Authorization"))
        return _json(200, {"ok": True})

    async def redirect(request: web.Request) -> web.Response:
        return web.Response(
            status=302,
            headers={
                "Location": (
                    f"http://injected:secret@127.0.0.1:{request.url.port}/destination"
                )
            },
        )

    client = await serve(
        {("GET", CASES): redirect, ("GET", "/destination"): destination}
    )

    with pytest.raises(SoarApiError, match="invalid Location"):
        await client.get(CASES)

    assert received == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "headers, match",
    [
        ([], "without Location"),
        ([("Location", "   ")], "without Location"),
        ([("Location", "/a"), ("Location", "/b")], "multiple Location"),
    ],
)
async def test_missing_or_duplicate_location_fails_on_first_hop(serve, headers, match):
    hits = 0

    async def redirect(_request: web.Request) -> web.Response:
        nonlocal hits
        hits += 1
        return web.Response(status=307, headers=headers)

    client = await serve({("POST", CASES): redirect})

    with pytest.raises(SoarApiError, match=match) as exc_info:
        await client.post(CASES, req={"comment": "ok"})

    assert hits == 1
    assert "outcome is unknown" in str(exc_info.value)


@pytest.mark.asyncio
async def test_get_valid_scopes_wraps_malformed_redirect_location(serve, monkeypatch):
    client = await serve(
        {
            ("GET", "/api/external/v1/settings/GetScopes"): web.Response(
                status=302, headers={"Location": "http://[::1"}
            )
        }
    )
    monkeypatch.setattr(bindings, "http_client", client)

    with pytest.raises(RuntimeError, match="invalid Location"):
        await bindings._get_valid_scopes()


@pytest.mark.asyncio
async def test_redirect_limit_matches_aiohttp_and_marks_write_outcome(serve):
    hits = 0

    async def loop(_request: web.Request) -> web.Response:
        nonlocal hits
        hits += 1
        return web.Response(status=307, headers={"Location": CASES})

    client = await serve({("POST", CASES): loop})

    with pytest.raises(SoarApiError, match="TooManyRedirects") as exc_info:
        await client.post(CASES, req={"comment": "ok"})

    assert hits == 10
    assert "outcome is unknown" in str(exc_info.value)


@pytest.mark.asyncio
async def test_redirect_chain_shares_total_session_timeout(serve):
    async def slow_hop(_request: web.Request) -> web.Response:
        await asyncio.sleep(0.1)
        return web.Response(status=302, headers={"Location": CASES})

    client = await serve({("GET", CASES): slow_hop})
    client._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=0.25))

    with pytest.raises(SoarApiError, match="TimeoutError"):
        await client.get(CASES)


@pytest.mark.asyncio
async def test_write_connect_error_after_redirect_marks_outcome_unknown(
    serve, monkeypatch
):
    client = await serve(
        {
            ("POST", CASES): web.Response(
                status=302, headers={"Location": "/destination"}
            )
        }
    )
    conn_key = aiohttp.client_reqrep.ConnectionKey(
        "127.0.0.1", 80, False, True, None, None, None
    )

    def failing_get(*_args, **_kwargs):
        raise aiohttp.ClientConnectorError(conn_key, OSError("refused"))

    monkeypatch.setattr(client._get_session(), "get", failing_get)

    with pytest.raises(SoarApiError, match="outcome is unknown"):
        await client.post(CASES, req={"comment": "ok"})


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["get", "post", "patch"])
@pytest.mark.parametrize("status", [400, 401, 403, 404, 500, 503])
async def test_error_status_raises_with_status_and_detail(serve, method, status):
    client = await serve(
        {(method.upper(), CASES): _json(status, {"message": "AppKey not authorized"})}
    )

    with pytest.raises(SoarApiError) as exc_info:
        await getattr(client, method)(CASES)

    message = str(exc_info.value)
    assert f"HTTP {status}" in message
    assert method.upper() in message
    assert CASES in message
    assert "AppKey not authorized" in message
    assert "test-app-key" not in message


@pytest.mark.asyncio
async def test_long_error_body_is_truncated(serve):
    client = await serve({("GET", CASES): web.Response(status=500, text="x" * 10_000)})

    with pytest.raises(SoarApiError) as exc_info:
        await client.get(CASES)

    assert len(str(exc_info.value)) < 1_000


@pytest.mark.asyncio
async def test_query_string_is_not_echoed_in_error(serve):
    client = await serve({("GET", INSTANCES): _json(403, {})})

    with pytest.raises(SoarApiError) as exc_info:
        await client.get(
            INSTANCES + "?$select=identifier", params={"pageToken": "secret-token"}
        )

    message = str(exc_info.value)
    assert INSTANCES in message
    assert "secret-token" not in message
    assert "$select" not in message


@pytest.mark.asyncio
async def test_connection_refused_raises():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    client = HttpClient(f"http://127.0.0.1:{port}", "test-app-key")
    try:
        with pytest.raises(SoarApiError) as exc_info:
            await client.get(CASES)
    finally:
        await client.close()

    assert "GET" in str(exc_info.value) and CASES in str(exc_info.value)


@pytest.mark.asyncio
async def test_timeout_raises(serve, monkeypatch):
    client = await serve({("GET", CASES): _json(200, {})})

    def timing_out_get(*_args, **_kwargs):
        raise TimeoutError()

    monkeypatch.setattr(client._get_session(), "get", timing_out_get)
    with pytest.raises(SoarApiError) as exc_info:
        await client.get(CASES)

    assert "TimeoutError" in str(exc_info.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["get", "post", "patch"])
async def test_success_still_returns_json(serve, method):
    client = await serve({(method.upper(), CASES): _json(200, {"cases": [{"id": 1}]})})

    assert await getattr(client, method)(CASES) == {"cases": [{"id": 1}]}


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["get", "post", "patch"])
@pytest.mark.parametrize("status", [200, 204])
async def test_empty_success_body_returns_none(serve, method, status):
    client = await serve({(method.upper(), CASES): web.Response(status=status)})

    assert await getattr(client, method)(CASES) is None


@pytest.mark.asyncio
async def test_non_json_success_body_is_not_an_error(serve):
    client = await serve(
        {("GET", CASES): web.Response(status=200, text="ok", content_type="text/plain")}
    )

    assert await client.get(CASES) is None


@pytest.mark.asyncio
async def test_get_valid_scopes_reports_http_error(serve, monkeypatch):
    client = await serve(
        {
            ("GET", "/api/external/v1/settings/GetScopes"): _json(
                401, {"message": "bad key"}
            )
        }
    )
    monkeypatch.setattr(bindings, "http_client", client)

    with pytest.raises(RuntimeError) as exc_info:
        await bindings._get_valid_scopes()

    message = str(exc_info.value)
    assert "credentials" in message.lower()
    assert "HTTP 401" in message


async def _call(client: HttpClient, monkeypatch, tool: str, args: dict):
    monkeypatch.setattr(bindings, "http_client", client)
    monkeypatch.setattr(bindings, "valid_scopes", {"All entities"})
    mcp = FastMCP("test")
    case_management.register_tools(mcp)
    carbonblackdefense.register_tools(mcp)
    async with create_connected_server_and_client_session(mcp._mcp_server) as session:
        return await session.call_tool(tool, args)


CB_ARGS = {
    "case_id": "1",
    "alert_group_identifiers": ["a"],
    "policy_name": "p",
    "target_entities": [],
}


@pytest.mark.asyncio
async def test_case_tool_reports_http_error_to_mcp_client(serve, monkeypatch):
    client = await serve(
        {("GET", CASES): _json(403, {"message": "AppKey not authorized"})}
    )

    result = await _call(client, monkeypatch, "list_cases", {})

    assert result.isError is True
    text = " ".join(c.text for c in result.content)
    assert "HTTP 403" in text and "AppKey not authorized" in text


@pytest.mark.asyncio
async def test_case_tool_success_unchanged(serve, monkeypatch):
    client = await serve({("GET", CASES): _json(200, {"cases": []})})

    result = await _call(client, monkeypatch, "list_cases", {})

    assert result.isError is False
    assert '"cases"' in result.content[0].text


@pytest.mark.asyncio
async def test_marketplace_action_reports_failed_execution(serve, monkeypatch):
    client = await serve(
        {
            ("GET", INSTANCES): _json(
                200, {"integration_instances": [{"identifier": "inst-1"}]}
            ),
            ("POST", EXECUTE): _json(500, {"message": "internal error"}),
        }
    )

    result = await _call(client, monkeypatch, "cb_defense_delete_policy", CB_ARGS)

    text = " ".join(c.text for c in result.content)
    assert '"Failed"' in text
    assert "HTTP 500" in text and "internal error" in text


@pytest.mark.asyncio
async def test_marketplace_action_reports_failed_instance_lookup(serve, monkeypatch):
    client = await serve({("GET", INSTANCES): _json(403, {"message": "forbidden"})})

    result = await _call(client, monkeypatch, "cb_defense_delete_policy", CB_ARGS)

    text = " ".join(c.text for c in result.content)
    assert '"Failed"' in text
    assert "HTTP 403" in text
    assert "NoneType" not in text


CASE_DETAILS = "/api/1p/external/v1/cases/7"
CASE_ALERTS = "/api/1p/external/v1.0/cases/7/caseAlerts"
CASE_COMMENTS = "/api/1p/external/v1/cases/7/comments"


@pytest.mark.asyncio
async def test_full_details_keeps_parts_that_loaded(serve, monkeypatch):
    client = await serve(
        {
            ("GET", CASE_DETAILS): _json(200, {"id": 7, "name": "phish"}),
            ("GET", CASE_ALERTS): _json(200, {"alerts": [{"id": 1}]}),
            ("GET", CASE_COMMENTS): _json(403, {"message": "no comment access"}),
        }
    )

    result = await _call(client, monkeypatch, "get_case_full_details", {"case_id": "7"})

    assert result.isError is False
    data = json.loads(result.content[0].text)
    assert data["case_details"] == {"id": 7, "name": "phish"}
    assert data["case_alerts"] == {"alerts": [{"id": 1}]}
    assert "HTTP 403" in data["case_comments"]["error"]
    assert "no comment access" in data["case_comments"]["error"]


@pytest.mark.asyncio
async def test_full_details_errors_when_every_part_fails(serve, monkeypatch):
    client = await serve(
        {
            ("GET", CASE_DETAILS): _json(404, {}),
            ("GET", CASE_ALERTS): _json(404, {}),
            ("GET", CASE_COMMENTS): _json(404, {}),
        }
    )

    result = await _call(client, monkeypatch, "get_case_full_details", {"case_id": "7"})

    assert result.isError is True
    assert "HTTP 404" in result.content[0].text


@pytest.mark.asyncio
async def test_success_body_uses_declared_charset(serve):
    body = '{"name": "café"}'.encode("latin-1")
    client = await serve(
        {
            ("GET", CASES): web.Response(
                status=200,
                body=body,
                content_type="application/json",
                charset="latin-1",
            )
        }
    )

    assert await client.get(CASES) == {"name": "café"}


@pytest.mark.asyncio
async def test_unknown_charset_is_not_an_error(serve):
    client = await serve(
        {
            ("GET", CASES): web.Response(
                status=200,
                body=b"{}",
                headers={"Content-Type": "application/json; charset=no-such-charset"},
            )
        }
    )

    assert await client.get(CASES) is None


@pytest.mark.asyncio
async def test_redirect_loop_does_not_echo_query_string(serve):
    async def loop(request: web.Request) -> web.Response:
        raise web.HTTPFound(f"{INSTANCES}?{request.query_string}")

    client = await serve({("GET", INSTANCES): loop})

    with pytest.raises(SoarApiError) as exc_info:
        await client.get(INSTANCES, params={"pageToken": "secret-token"})

    message = str(exc_info.value)
    assert "TooManyRedirects" in message
    assert "secret-token" not in message
    assert client.base_url not in message


@pytest.mark.asyncio
async def test_connection_timeout_does_not_echo_url(serve, monkeypatch):
    client = await serve({})
    url = f"{client.base_url}{CASES}?pageToken=secret-token"

    def timing_out(*_args, **_kwargs):
        raise aiohttp.ConnectionTimeoutError(f"Connection timeout to host {url}")

    monkeypatch.setattr(client._get_session(), "post", timing_out)
    with pytest.raises(SoarApiError) as exc_info:
        await client.post(CASES, req={})

    message = str(exc_info.value)
    assert "ConnectionTimeoutError" in message
    assert "secret-token" not in message
    # The request never left, so nothing can have run on SOAR.
    assert "outcome is unknown" not in message


@pytest.mark.asyncio
async def test_missing_soar_url_is_named(monkeypatch):
    client = HttpClient(None, "test-app-key")
    monkeypatch.setattr(bindings, "http_client", client)
    try:
        with pytest.raises(SoarApiError, match="SOAR_URL"):
            await client.get(CASES)
        with pytest.raises(RuntimeError, match="SOAR_URL"):
            await bindings._get_valid_scopes()
    finally:
        await client.close()


@pytest_asyncio.fixture
async def dropping_server() -> AsyncIterator[str]:
    """A server that reads the request and closes the connection unanswered."""

    async def handle(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.close()
    await server.wait_closed()


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["post", "patch"])
async def test_write_dropped_after_sending_has_unknown_outcome(dropping_server, method):
    client = HttpClient(dropping_server, "test-app-key")
    try:
        with pytest.raises(SoarApiError) as exc_info:
            await getattr(client, method)(EXECUTE, req={"x": 1})
    finally:
        await client.close()

    message = str(exc_info.value)
    assert "ServerDisconnectedError" in message
    assert "outcome is unknown" in message
    assert "check SOAR before retrying" in message


@pytest.mark.asyncio
async def test_read_dropped_is_plain_failure(dropping_server):
    client = HttpClient(dropping_server, "test-app-key")
    try:
        with pytest.raises(SoarApiError) as exc_info:
            await client.get(CASES)
    finally:
        await client.close()

    assert "outcome is unknown" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_refused_write_has_no_unknown_outcome():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    client = HttpClient(f"http://127.0.0.1:{port}", "test-app-key")
    try:
        with pytest.raises(SoarApiError) as exc_info:
            await client.post(EXECUTE, req={})
    finally:
        await client.close()

    message = str(exc_info.value)
    assert "ClientConnectorError" in message
    assert "outcome is unknown" not in message


@pytest.mark.asyncio
async def test_marketplace_action_reports_unknown_outcome(
    serve, dropping_server, monkeypatch
):
    instances = await serve(
        {
            ("GET", INSTANCES): _json(
                200, {"integration_instances": [{"identifier": "inst-1"}]}
            )
        }
    )
    client = HttpClient(dropping_server, "test-app-key")
    real_get = client.get

    async def get(endpoint, params=None):
        if endpoint.startswith(INSTANCES):
            return await instances.get(endpoint, params=params)
        return await real_get(endpoint, params=params)

    monkeypatch.setattr(client, "get", get)
    try:
        result = await _call(client, monkeypatch, "cb_defense_delete_policy", CB_ARGS)
    finally:
        await client.close()

    text = " ".join(c.text for c in result.content)
    assert '"Failed"' in text
    assert "outcome is unknown" in text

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
"""Tool parameters that default to None must accept an explicit null.

Covers the core case management tools and every marketplace module.
"""

import json
from pathlib import Path
from unittest import mock

import jsonschema
import pytest

mcp_memory = pytest.importorskip("mcp.shared.memory")
client_session = mcp_memory.create_connected_server_and_client_session

from mcp.server.fastmcp import FastMCP
from secops_soar_mcp import case_management
from secops_soar_mcp import server as soar_server
from secops_soar_mcp.utils.optional_str import OptionalStr

MARKETPLACE_DIR = (
    Path(__file__).resolve().parents[2] / "secops_soar_mcp" / "marketplace"
)


def _load_marketplace_module(path: Path):
    """Import a marketplace module the way the server does.

    The server loads modules by file path, so filenames with dots (such as
    tenable.io.py) work, and binds each module on its parent package.
    """
    name = "secops_soar_mcp.marketplace." + path.stem.replace(".", "_")
    return soar_server._load_marketplace_module(name, path)


def _full_server() -> FastMCP:
    """A server with the core tools and every marketplace module registered."""
    server = FastMCP("null-defaults")
    case_management.register_tools(server)
    for path in sorted(MARKETPLACE_DIR.glob("*.py")):
        if path.name != "__init__.py":
            _load_marketplace_module(path).register_tools(server)
    return server


async def _list_tools():
    async with client_session(_full_server()._mcp_server) as client:
        return (await client.list_tools()).tools


def _null_default_properties(tools):
    """Yield (tool name, property name, schema, tool schema) for default-null params."""
    for tool in tools:
        for name, prop in tool.inputSchema.get("properties", {}).items():
            if "default" in prop and prop["default"] is None:
                yield tool.name, name, prop, tool.inputSchema


@pytest.mark.asyncio
async def test_none_default_params_accept_null() -> None:
    """Params defaulting to None must accept an explicit null.

    Some MCP clients send every optional argument, using the advertised
    default (null). If the schema type excludes null, the call is rejected
    at argument validation instead of falling back to the default.
    """
    tools = await _list_tools()

    offenders = []
    for tool_name, name, prop, _ in _null_default_properties(tools):
        types = [prop.get("type")] + [
            option.get("type") for option in prop.get("anyOf", [])
        ]
        if "null" not in types:
            offenders.append(f"{tool_name}.{name}")

    assert offenders == [], f"{len(offenders)} offenders, e.g. {offenders[:5]}"


@pytest.mark.asyncio
async def test_null_validates_against_strict_json_schema() -> None:
    """A strict JSON Schema validator must accept null for every default-null param.

    A keyword such as `enum` applies next to `anyOf`, so an enum without
    null makes a strict validator reject the advertised default.
    """
    tools = await _list_tools()

    offenders = []
    checked = 0
    for tool_name, name, prop, tool_schema in _null_default_properties(tools):
        schema = {**prop, "$defs": tool_schema.get("$defs", {})}
        checked += 1
        try:
            jsonschema.Draft202012Validator(schema).validate(None)
        except jsonschema.ValidationError:
            offenders.append(f"{tool_name}.{name}")

    assert checked > 0
    assert offenders == [], f"{len(offenders)} offenders, e.g. {offenders[:5]}"


def test_optional_string_params_use_optional_str() -> None:
    """Every optional string param must be an `OptionalStr`, not `str | None`.

    FastMCP decodes a JSON-looking string argument unless the parameter is
    annotated exactly `str`, so a plain `str | None` rejects JSON text such as
    '{"a": 1}'. Any param left unconverted fails here, across the core and all
    marketplace tools.
    """
    optional_str_metadata = OptionalStr.__metadata__

    offenders = []
    checked = 0
    for tool in _full_server()._tool_manager.list_tools():
        for name, field in tool.fn_metadata.arg_model.model_fields.items():
            if field.default is not None:
                continue
            if field.annotation is str:
                checked += 1
                if not all(m in field.metadata for m in optional_str_metadata):
                    offenders.append(f"{tool.name}.{name}")
            elif field.annotation == (str | None):
                offenders.append(f"{tool.name}.{name}")

    assert checked > 1000
    assert offenders == [], f"{len(offenders)} offenders, e.g. {offenders[:5]}"


@pytest.mark.asyncio
async def test_create_case_priority_enum_allows_null() -> None:
    tools = await _list_tools()
    create_case = next(tool for tool in tools if tool.name == "create_case")

    priority = create_case.inputSchema["properties"]["priority"]
    assert None in priority["enum"]
    assert "PriorityHigh" in priority["enum"]


async def _call_core_tool(tool_name: str, arguments: dict) -> mock.AsyncMock:
    server = FastMCP("core-json-text")
    case_management.register_tools(server)

    fake_client = mock.AsyncMock()
    fake_client.post.return_value = {"ok": True}

    with mock.patch.object(case_management.bindings, "http_client", fake_client):
        async with client_session(server._mcp_server) as client:
            result = await client.call_tool(tool_name, arguments=arguments)

    assert not result.isError, result.content[0].text
    return fake_client.post


@pytest.mark.usefixtures("requires_verbatim_str")
@pytest.mark.asyncio
async def test_core_tool_accepts_json_text_in_optional_string() -> None:
    """create_case.description may hold JSON text such as an object."""
    post = await _call_core_tool(
        "create_case",
        {"name": "Case", "description": '{"source":"alert", "ids": [1,2], "ids": 3}'},
    )

    req = post.call_args.kwargs["req"]
    assert req["Description"] == '{"source":"alert", "ids": [1,2], "ids": 3}'


@pytest.mark.usefixtures("requires_verbatim_str")
@pytest.mark.asyncio
async def test_core_tool_accepts_json_array_text_in_optional_string() -> None:
    """close_case.tags may hold JSON array text."""
    post = await _call_core_tool(
        "close_case",
        {
            "case_id": "1",
            "root_cause": "Test",
            "comment": "Closing",
            "reason": "Maintenance",
            "tags": '["a",  "b"]',
        },
    )

    req = post.call_args.kwargs["req"]
    assert req["Tags"] == '["a",  "b"]'


@pytest.mark.asyncio
async def test_core_tool_accepts_null_for_optional_string() -> None:
    post = await _call_core_tool(
        "create_case",
        {"name": "Case", "priority": None, "description": None, "environment": None},
    )

    assert post.call_args.kwargs["req"] == {"Name": "Case"}


@pytest.mark.asyncio
async def test_csv_save_json_to_csv_accepts_null_overwrite() -> None:
    """An explicit null `overwrite` behaves like omitting it."""
    from secops_soar_mcp.marketplace import csv

    server = FastMCP("csv-null-default")
    csv.register_tools(server)

    fake_client = mock.AsyncMock()
    fake_client.get.return_value = {"integration_instances": [{"identifier": "csv-1"}]}
    fake_client.post.return_value = {"Status": "Completed"}

    with (
        mock.patch.object(csv.bindings, "http_client", fake_client),
        mock.patch.object(csv.bindings, "valid_scopes", {"All entities"}),
    ):
        async with client_session(server._mcp_server) as client:
            result = await client.call_tool(
                "csv_save_json_to_csv",
                arguments={
                    "case_id": "1",
                    "alert_group_identifiers": ["group-1"],
                    "json_object": "{}",
                    "file_path": "out.csv",
                    "target_entities": [],
                    "overwrite": None,
                },
            )

    assert not result.isError, result.content[0].text
    request = fake_client.post.call_args.kwargs["req"]
    script_params = json.loads(request["properties"]["ScriptParametersEntityFields"])
    assert "Overwrite" not in script_params


@pytest.mark.asyncio
@pytest.mark.parametrize("omit_content", [False, True])
async def test_email_v2_forward_email_accepts_null_content(omit_content) -> None:
    """`content` is optional for forwarding, so null or omitting it must not crash."""
    emailv2 = _load_marketplace_module(MARKETPLACE_DIR / "emailv2.py")

    server = FastMCP("emailv2-null-content")
    emailv2.register_tools(server)

    fake_client = mock.AsyncMock()
    fake_client.get.return_value = {
        "integration_instances": [{"identifier": "email-1"}]
    }
    fake_client.post.return_value = {"Status": "Completed"}

    arguments = {
        "case_id": "1",
        "alert_group_identifiers": ["group-1"],
        "folder_name": "Inbox",
        "message_id_of_email_to_forward": "<message-1@example.com>",
        "recipients": "analyst@example.com",
        "subject": "Fwd: report",
        "target_entities": [],
    }
    if not omit_content:
        arguments["content"] = None

    with (
        mock.patch.object(emailv2.bindings, "http_client", fake_client),
        mock.patch.object(emailv2.bindings, "valid_scopes", {"All entities"}),
    ):
        async with client_session(server._mcp_server) as client:
            result = await client.call_tool(
                "email_v2_forward_email", arguments=arguments
            )

    assert not result.isError, result.content[0].text
    request = fake_client.post.call_args.kwargs["req"]
    script_params = json.loads(request["properties"]["ScriptParametersEntityFields"])
    assert script_params["Subject"] == "Fwd: report"
    assert "Content" not in script_params


@pytest.mark.asyncio
async def test_email_v2_forward_email_sends_given_content() -> None:
    emailv2 = _load_marketplace_module(MARKETPLACE_DIR / "emailv2.py")

    server = FastMCP("emailv2-content")
    emailv2.register_tools(server)

    fake_client = mock.AsyncMock()
    fake_client.get.return_value = {
        "integration_instances": [{"identifier": "email-1"}]
    }
    fake_client.post.return_value = {"Status": "Completed"}

    content = {
        "Content": "See below.",
        "ContentTemplateName": None,
        "HtmlTemplateName": None,
    }
    with (
        mock.patch.object(emailv2.bindings, "http_client", fake_client),
        mock.patch.object(emailv2.bindings, "valid_scopes", {"All entities"}),
    ):
        async with client_session(server._mcp_server) as client:
            result = await client.call_tool(
                "email_v2_forward_email",
                arguments={
                    "case_id": "1",
                    "alert_group_identifiers": ["group-1"],
                    "folder_name": "Inbox",
                    "message_id_of_email_to_forward": "<message-1@example.com>",
                    "recipients": "analyst@example.com",
                    "subject": "Fwd: report",
                    "content": content,
                    "target_entities": [],
                },
            )

    assert not result.isError, result.content[0].text
    request = fake_client.post.call_args.kwargs["req"]
    script_params = json.loads(request["properties"]["ScriptParametersEntityFields"])
    assert script_params["Content"] == content

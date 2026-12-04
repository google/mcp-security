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
"""Optional string parameters must still accept JSON text.

FastMCP decodes a string argument that holds a JSON object or array when the
parameter is not annotated exactly `str`, which makes a plain `str | None`
parameter reject '{"field": "value"}'. OptionalStr is annotated exactly `str`
so the text reaches the tool verbatim.
"""

import json
from typing import Annotated
from unittest import mock

import pytest
from mcp.server.fastmcp import FastMCP
from pydantic import Field, TypeAdapter, ValidationError
from secops_soar_mcp.utils.optional_str import OptionalStr

mcp_memory = pytest.importorskip("mcp.shared.memory")
client_session = mcp_memory.create_connected_server_and_client_session

# Text that FastMCP would decode and re-encode into different text if the
# parameter were not annotated exactly `str`.
JSON_TEXT = [
    '{"field": "value"}',
    '["a", "b"]',
    "{}",
    "[]",
    '{"é": ["ü", 1]}',
    '{"a":1,"a":2}',
    '{"id": 1234567890.12345678901}',
    '{"q":"\\u00e9"}',
    "[1.0e2, 0.10]",
    "  [1] ",
    '{"b": 1, "a": 2}',
    "[NaN]",
    '{"a": 1e999}',
]
PLAIN_TEXT = [
    "plain text",
    "true",
    "false",
    "123",
    "1.5",
    '"quoted"',
    "",
    "[not json",
]


def _echo_server() -> FastMCP:
    server = FastMCP("optional-str")

    @server.tool()
    async def echo(
        value: Annotated[OptionalStr, Field(default=None, description="Any text.")],
    ) -> dict:
        return {"value": value}

    return server


async def _echo(arguments: dict) -> object:
    async with client_session(_echo_server()._mcp_server) as client:
        result = await client.call_tool("echo", arguments=arguments)
    assert not result.isError, result.content[0].text
    return json.loads(result.content[0].text)["value"]


@pytest.mark.usefixtures("requires_verbatim_str")
@pytest.mark.asyncio
@pytest.mark.parametrize("text", JSON_TEXT)
async def test_json_text_arrives_verbatim(text) -> None:
    assert await _echo({"value": text}) == text


@pytest.mark.asyncio
@pytest.mark.parametrize("text", PLAIN_TEXT)
async def test_other_text_arrives_unchanged(text) -> None:
    assert await _echo({"value": text}) == text


@pytest.mark.asyncio
async def test_null_and_omitted_arrive_as_none() -> None:
    assert await _echo({"value": None}) is None
    assert await _echo({}) is None


@pytest.mark.usefixtures("requires_verbatim_str")
@pytest.mark.asyncio
async def test_null_text_stays_a_string() -> None:
    assert await _echo({"value": "null"}) == "null"


@pytest.mark.asyncio
async def test_schema_is_nullable_string() -> None:
    async with client_session(_echo_server()._mcp_server) as client:
        tool = (await client.list_tools()).tools[0]

    assert tool.inputSchema["properties"]["value"] == {
        "anyOf": [{"type": "string"}, {"type": "null"}],
        "default": None,
        "description": "Any text.",
        "title": "Value",
    }


@pytest.mark.usefixtures("requires_verbatim_str")
@pytest.mark.asyncio
async def test_marketplace_json_parameter_reaches_the_action() -> None:
    """arcsight additional_fields documents its format as a JSON object."""
    from secops_soar_mcp.marketplace import arcsight

    server = FastMCP("arcsight-json-text")
    arcsight.register_tools(server)

    fake_client = mock.AsyncMock()
    fake_client.get.return_value = {
        "integration_instances": [{"identifier": "arcsight-1"}]
    }
    fake_client.post.return_value = {"Status": "Completed"}

    with (
        mock.patch.object(arcsight.bindings, "http_client", fake_client),
        mock.patch.object(arcsight.bindings, "valid_scopes", {"All entities"}),
    ):
        async with client_session(server._mcp_server) as client:
            result = await client.call_tool(
                "arcsight_add_entities_to_active_list",
                arguments={
                    "case_id": "1",
                    "alert_group_identifiers": ["group-1"],
                    "active_list_name": "watchlist",
                    "entity_column": "entity",
                    "additional_fields": '{"Column_1":"Value_1", "b":1}',
                    "target_entities": [],
                },
            )

    assert not result.isError, result.content[0].text
    request = fake_client.post.call_args.kwargs["req"]
    script_params = json.loads(request["properties"]["ScriptParametersEntityFields"])
    assert script_params["Additional Fields"] == '{"Column_1":"Value_1", "b":1}'


@pytest.mark.usefixtures("requires_verbatim_str")
@pytest.mark.asyncio
async def test_marketplace_json_array_parameter_reaches_the_action() -> None:
    """arcsight entries_json documents its format as a JSON array."""
    from secops_soar_mcp.marketplace import arcsight

    server = FastMCP("arcsight-json-array")
    arcsight.register_tools(server)

    fake_client = mock.AsyncMock()
    fake_client.get.return_value = {
        "integration_instances": [{"identifier": "arcsight-1"}]
    }
    fake_client.post.return_value = {"Status": "Completed"}

    entries = '[{"Column_1":"Value_1"},  {"Column_1": "Value_2"}]'
    with (
        mock.patch.object(arcsight.bindings, "http_client", fake_client),
        mock.patch.object(arcsight.bindings, "valid_scopes", {"All entities"}),
    ):
        async with client_session(server._mcp_server) as client:
            result = await client.call_tool(
                "arcsight_add_entries_to_activelist",
                arguments={
                    "case_id": "1",
                    "alert_group_identifiers": ["group-1"],
                    "active_list_name": "watchlist",
                    "entries_json": entries,
                    "target_entities": [],
                },
            )

    assert not result.isError, result.content[0].text
    request = fake_client.post.call_args.kwargs["req"]
    script_params = json.loads(request["properties"]["ScriptParametersEntityFields"])
    assert script_params["Entries JSON"] == entries


@pytest.mark.parametrize(
    "value", [{"a": float("nan")}, [float("inf")], {"a": object()}, [{1, 2}]]
)
def test_decoded_value_that_is_not_strict_json_is_a_validation_error(value) -> None:
    """A dict or list holding NaN, Infinity or a non-serializable value fails cleanly.

    This is what older `mcp` 1.x releases hand over after decoding JSON text.
    """
    with pytest.raises(ValidationError):
        TypeAdapter(OptionalStr).validate_python(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [({"a": 1}, '{"a": 1}'), (["x", 2], '["x", 2]'), (None, None)],
)
def test_decoded_value_is_re_encoded_as_text(value, expected) -> None:
    """Covers older `mcp` 1.x releases that decode JSON text even for `str`."""
    assert TypeAdapter(OptionalStr).validate_python(value) == expected

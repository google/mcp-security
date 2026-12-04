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
"""SCC tool parameters that default to None must accept an explicit null."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

mcp_memory = pytest.importorskip("mcp.shared.memory")
client_session = mcp_memory.create_connected_server_and_client_session

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# scc_mcp builds both Google Cloud clients at import time, which probes for
# Application Default Credentials (a ~30 second metadata server stall when
# there are none). Patch the client classes so importing stays fast and offline.
with (
    patch("google.cloud.securitycenter_v2.SecurityCenterClient"),
    patch("google.cloud.asset_v1.AssetServiceClient"),
):
    import scc_mcp


@pytest.mark.asyncio
async def test_none_default_params_accept_null() -> None:
    """Params defaulting to None must accept an explicit null.

    Some MCP clients send every optional argument, using the advertised
    default (null). If the schema type excludes null, the call is rejected
    at argument validation instead of falling back to the default.
    """
    async with client_session(scc_mcp.mcp._mcp_server) as client:
        tools_result = await client.list_tools()

    offenders = []
    for tool in tools_result.tools:
        for name, prop in tool.inputSchema.get("properties", {}).items():
            if "default" not in prop or prop["default"] is not None:
                continue
            types = [prop.get("type")] + [
                option.get("type") for option in prop.get("anyOf", [])
            ]
            if "null" not in types:
                offenders.append(f"{tool.name}.{name}")

    assert offenders == []


@pytest.mark.asyncio
async def test_search_findings_accepts_null_severity() -> None:
    """An explicit null `severity` behaves like omitting it."""
    scc_client = MagicMock()
    scc_client.list_findings.return_value.pages = []

    with patch.object(scc_mcp, "scc_client", scc_client):
        async with client_session(scc_mcp.mcp._mcp_server) as client:
            result = await client.call_tool(
                "search_findings",
                arguments={"project_id": "my-proj", "severity": None},
            )

    assert not result.isError, result.content[0].text
    request = scc_client.list_findings.call_args.kwargs["request"]
    assert request["filter"] == 'state="ACTIVE"'


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "arguments", "method"),
    [
        ("search_findings", {"project_id": "my-proj"}, "list_findings"),
        (
            "search_findings_by_compliance",
            {"project_id": "my-proj", "compliance_standard": "cis"},
            "list_findings",
        ),
    ],
)
async def test_null_state_searches_all_states(tool, arguments, method) -> None:
    """The docs say state=None searches all states, so null must be accepted."""
    scc_client = MagicMock()
    getattr(scc_client, method).return_value.pages = []

    with patch.object(scc_mcp, "scc_client", scc_client):
        async with client_session(scc_mcp.mcp._mcp_server) as client:
            result = await client.call_tool(
                tool, arguments={**arguments, "state": None}
            )

    assert not result.isError, result.content[0].text
    request = getattr(scc_client, method).call_args.kwargs["request"]
    assert "state=" not in request.get("filter", "")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "required"),
    [
        ("get_finding_details", ["finding_id"]),
        ("set_finding_mute", ["finding_id", "mute"]),
    ],
)
async def test_finding_parameters_are_required_in_schema(tool, required) -> None:
    """Parameters the tool documents as required must not advertise a null default."""
    async with client_session(scc_mcp.mcp._mcp_server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}

    schema = tools[tool].inputSchema
    for name in required:
        assert name in schema["required"]
        assert "default" not in schema["properties"][name]
        assert schema["properties"][name]["type"] == "string"
    assert "project_id" not in schema.get("required", [])
    assert "organization_id" not in schema.get("required", [])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("get_finding_details", {"project_id": "my-proj"}),
        ("get_finding_details", {"project_id": "my-proj", "finding_id": None}),
        ("set_finding_mute", {"project_id": "my-proj", "mute": "MUTED"}),
        ("set_finding_mute", {"project_id": "my-proj", "finding_id": "f1"}),
        (
            "set_finding_mute",
            {"project_id": "my-proj", "finding_id": "f1", "mute": None},
        ),
        (
            "set_finding_mute",
            {"project_id": "my-proj", "finding_id": None, "mute": "MUTED"},
        ),
    ],
)
async def test_omitted_or_null_required_finding_parameter_is_rejected(
    tool, arguments
) -> None:
    """Omitted or null required parameters fail at validation, before the tool runs."""
    scc_client = MagicMock()

    with patch.object(scc_mcp, "scc_client", scc_client):
        async with client_session(scc_mcp.mcp._mcp_server) as client:
            result = await client.call_tool(tool, arguments=arguments)

    assert result.isError
    assert "validation error" in result.content[0].text
    scc_client.list_findings.assert_not_called()
    scc_client.set_mute.assert_not_called()


@pytest.mark.asyncio
async def test_get_finding_details_accepts_keyword_arguments() -> None:
    """Callers that pass finding_id by keyword keep working."""
    scc_client = MagicMock()
    scc_client.list_findings.return_value.pages = []

    with patch.object(scc_mcp, "scc_client", scc_client):
        async with client_session(scc_mcp.mcp._mcp_server) as client:
            result = await client.call_tool(
                "get_finding_details",
                arguments={
                    "project_id": "my-proj",
                    "finding_id": "f1",
                    "include_resource_details": False,
                },
            )

    assert not result.isError, result.content[0].text
    scc_client.list_findings.assert_called_once()

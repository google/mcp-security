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
"""Unit tests for reference list management tools.

The tools run against the real secops ChronicleClient and only the sending of
its HTTP requests is faked, because a mocked client accepts arguments that the
library rejects.
"""

import json
from unittest.mock import MagicMock, patch

import pytest
import requests
from mcp.shared.memory import (
    create_connected_server_and_client_session as client_session,
)
from secops.chronicle.client import ChronicleClient

from secops_mcp.server import server


@pytest.fixture
def send():
    response = MagicMock(status_code=200)
    response.json.return_value = {
        "name": "projects/p/locations/us/instances/i/referenceLists/my_list",
    }
    session = requests.Session()
    session.trust_env = False
    session.send = MagicMock(return_value=response)
    client = ChronicleClient(
        project_id="test-project",
        customer_id="11111111-1111-4111-8111-111111111111",
        session=session,
    )
    with patch(
        "secops_mcp.tools.reference_list_management.get_chronicle_client",
        return_value=client,
    ):
        yield session.send


async def _create_reference_list(**arguments) -> str:
    async with client_session(server._mcp_server) as client:
        result = await client.call_tool(
            "create_reference_list",
            {"name": "my_list", "description": "d", **arguments},
        )
    text = result.content[0].text
    assert result.structuredContent == {"result": text}
    return text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments,shown,sent",
    [
        ({}, "STRING", "REFERENCE_LIST_SYNTAX_TYPE_PLAIN_TEXT_STRING"),
        (
            {"syntax_type": "STRING"},
            "STRING",
            "REFERENCE_LIST_SYNTAX_TYPE_PLAIN_TEXT_STRING",
        ),
        ({"syntax_type": "CIDR"}, "CIDR", "REFERENCE_LIST_SYNTAX_TYPE_CIDR"),
        ({"syntax_type": "REGEX"}, "REGEX", "REFERENCE_LIST_SYNTAX_TYPE_REGEX"),
    ],
)
async def test_create_reference_list_sends_syntax_type(send, arguments, shown, sent):
    text = await _create_reference_list(entries=["10.0.0.0/8"], **arguments)

    assert text.startswith("Successfully created reference list: my_list\n")
    assert f"\nSyntax Type: {shown}\n" in text
    send.assert_called_once()
    assert json.loads(send.call_args.args[0].body) == {
        "description": "d",
        "entries": [{"value": "10.0.0.0/8"}],
        "syntaxType": sent,
    }


@pytest.mark.asyncio
async def test_create_reference_list_rejects_invalid_cidr_entry(send):
    text = await _create_reference_list(entries=["not-a-range"], syntax_type="CIDR")

    assert text.startswith("Error creating reference list my_list: ")
    assert "not-a-range" in text
    send.assert_not_called()


@pytest.mark.asyncio
async def test_create_reference_list_names_valid_syntax_types(send):
    text = await _create_reference_list(entries=["a"], syntax_type="GLOB")

    assert text.startswith(
        "Error creating reference list my_list: syntax_type must be one of "
    )
    assert text.endswith(", got GLOB")
    for syntax_type in ("STRING", "CIDR", "REGEX"):
        assert syntax_type in text
    send.assert_not_called()

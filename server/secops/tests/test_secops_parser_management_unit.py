"""Unit tests for parser management tools."""

import sys
import os
import pytest
from unittest.mock import MagicMock, patch

# Ensure server/secops is in path to import secops_mcp
current_dir = os.path.dirname(os.path.abspath(__file__))
server_secops_dir = os.path.dirname(current_dir)
if server_secops_dir not in sys.path:
    sys.path.append(server_secops_dir)

# Mock secops if not installed (for unit testing without dependencies)
try:
    import secops
except ImportError:
    mock_secops = MagicMock()
    sys.modules["secops"] = mock_secops
    sys.modules["secops.chronicle"] = MagicMock()
    sys.modules["secops.exceptions"] = MagicMock()

# Mock mcp if not installed
try:
    import mcp
except ImportError:
    mock_mcp = MagicMock()
    sys.modules["mcp"] = mock_mcp
    sys.modules["mcp.server"] = MagicMock()
    sys.modules["mcp.server.fastmcp"] = MagicMock()

    def tool_decorator(*args, **kwargs):
        def wrapper(func):
            return func
        return wrapper

    mock_fastmcp_instance = MagicMock()
    mock_fastmcp_instance.tool.side_effect = tool_decorator
    sys.modules["mcp.server.fastmcp"].FastMCP.return_value = mock_fastmcp_instance

from secops_mcp.tools.parser_management import (
    list_parsers,
    run_parser_against_sample_logs,
)


@pytest.fixture
def mock_chronicle_client():
    client = MagicMock()
    client.list_parsers.return_value = []
    return client


@pytest.fixture
def mock_get_client(mock_chronicle_client):
    with patch(
        "secops_mcp.tools.parser_management.get_chronicle_client",
        return_value=mock_chronicle_client,
    ):
        yield mock_chronicle_client


@pytest.mark.asyncio
async def test_list_parsers_defaults_pass_wildcard_log_type(mock_get_client):
    """By default, list_parsers should query across all log types with as_list=False."""
    await list_parsers(project_id="test", customer_id="test", region="us")

    mock_get_client.list_parsers.assert_called_once_with(
        log_type="-",
        page_size=None,
        page_token=None,
        filter=None,
        as_list=False,
    )


@pytest.mark.asyncio
async def test_list_parsers_forwards_all_args(mock_get_client):
    """Caller-provided log_type, pagination, and filter should pass through verbatim."""
    await list_parsers(
        log_type="OKTA",
        page_size=25,
        page_token="tok123",
        filter='STATE="ACTIVE"',
        project_id="test",
        customer_id="test",
        region="us",
    )

    mock_get_client.list_parsers.assert_called_once_with(
        log_type="OKTA",
        page_size=25,
        page_token="tok123",
        filter='STATE="ACTIVE"',
        as_list=False,
    )


@pytest.mark.asyncio
async def test_list_parsers_empty_response(mock_get_client):
    """An empty parser list should return a dict with an empty parsers list."""
    mock_get_client.list_parsers.return_value = []

    result = await list_parsers(
        log_type="OKTA", project_id="test", customer_id="test", region="us"
    )

    assert isinstance(result, dict)
    assert "parsers" in result
    assert result["parsers"] == []


@pytest.mark.asyncio
async def test_list_parsers_formats_results(mock_get_client):
    """Result should include raw parsers directly."""
    parsers = [
        {
            "name": "projects/p/locations/us/instances/i/logTypes/OKTA/parsers/pa_abc",
            "state": "ACTIVE",
            "type": "CUSTOM",
            "createTime": "2025-01-01T00:00:00Z",
        },
        {
            "name": "projects/p/locations/us/instances/i/logTypes/WINDOWS_AD/parsers/pa_def",
            "state": "INACTIVE",
            "type": "PREBUILT",
            "createTime": "2025-02-02T00:00:00Z",
        },
    ]
    mock_get_client.list_parsers.return_value = parsers

    result = await list_parsers(project_id="test", customer_id="test", region="us")

    assert isinstance(result, dict)
    assert "parsers" in result
    assert result["parsers"] == parsers


@pytest.mark.asyncio
async def test_list_parsers_handles_missing_fields(mock_get_client):
    """Parsers missing optional fields should still be returned verbatim."""
    parsers = [{"name": ""}]
    mock_get_client.list_parsers.return_value = parsers

    result = await list_parsers(project_id="test", customer_id="test", region="us")

    assert isinstance(result, dict)
    assert "parsers" in result
    assert result["parsers"] == parsers


@pytest.mark.asyncio
async def test_list_parsers_returns_pagination_token_when_page_size_set(mock_get_client):
    """When the SDK returns a paginated dict, nextPageToken should flow back to the caller."""
    parsers = [
        {
            "name": "projects/p/locations/us/instances/i/logTypes/OKTA/parsers/pa_abc",
            "state": "ACTIVE",
        }
    ]
    mock_get_client.list_parsers.return_value = {
        "parsers": parsers,
        "nextPageToken": "next-token-xyz",
    }

    result = await list_parsers(
        page_size=10, project_id="test", customer_id="test", region="us"
    )

    assert isinstance(result, dict)
    assert result["parsers"] == parsers
    assert result["nextPageToken"] == "next-token-xyz"


@pytest.mark.asyncio
async def test_list_parsers_returns_error_string_on_exception(mock_get_client):
    """SDK errors should be caught and returned as a dict with error and empty parsers."""
    mock_get_client.list_parsers.side_effect = RuntimeError("boom")

    result = await list_parsers(
        log_type="OKTA", project_id="test", customer_id="test", region="us"
    )

    assert isinstance(result, dict)
    assert "error" in result
    assert "parsers" in result
    assert result["parsers"] == []
    assert "Error listing parsers" in result["error"]
    assert "boom" in result["error"]
    assert "OKTA" in result["error"]


@pytest.mark.asyncio
async def test_run_parser_reports_error_of_failed_log(mock_get_client):
    """The API reports a log it cannot normalize in `error`, not in `errors`."""
    mock_get_client.run_parser.return_value = {
        "runParserResults": [
            {
                "log": "YmFkIGxvZw==",
                "error": {"code": 3, "message": "filter grok (1) failed"},
            },
            {
                "log": "Z29vZCBsb2c=",
                "parsedEvents": {
                    "events": [{"event": {"metadata": {"eventType": "GENERIC_EVENT"}}}]
                },
            },
        ]
    }

    result = await run_parser_against_sample_logs(
        log_type="OKTA",
        parser_code="filter {}",
        sample_logs=["bad log", "good log"],
        project_id="test",
        customer_id="test",
        region="us",
    )

    failed, parsed = result.split("Log 2 Results:")
    assert "No parsed events generated" in failed
    assert "filter grok (1) failed" in failed
    assert "Successfully parsed 1 UDM event(s)" in parsed
    assert "error" not in parsed

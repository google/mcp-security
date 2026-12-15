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
"""Unit tests for event unpacking and display in example.py."""

import importlib.util
import pathlib
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

EXAMPLE_PATH = pathlib.Path(__file__).resolve().parent.parent / "example.py"
PROJECT_ID = "example-project"
CUSTOMER_ID = "a1b2c3d4-e5f6-4321-abcd-ef1234567890"
UNRELATED_TOOLS = (
    "get_security_alerts",
    "lookup_entity",
    "list_security_rules",
    "get_ioc_matches",
    "search_security_rules",
)


def _load_example():
    spec = importlib.util.spec_from_file_location(
        "secops_example_runtime", EXAMPLE_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_udm_event(
    timestamp: str = "2026-01-01T00:00:00Z",
    event_type: str = "NETWORK_CONNECTION",
    src_ip: str = "10.0.0.1",
    dst_ip: str = "8.8.8.8",
) -> dict:
    """Return a Chronicle :udmSearch Event resource matching event.proto."""
    return {
        "name": f"projects/{PROJECT_ID}/locations/us/instances/{CUSTOMER_ID}/events/e1",
        "udm": {
            "metadata": {
                "eventTimestamp": timestamp,
                "eventType": event_type,
            },
            "principal": {"ip": [src_ip], "port": 12345},
            "target": {"ip": [dst_ip], "port": 443},
            "network": {"ipProtocol": "TCP", "applicationProtocol": "HTTPS"},
        },
    }


def _section(output: str, start_header: str, end_header: str) -> str:
    after_start = output.split(start_header, 1)[1]
    return after_start.split(end_header, 1)[0]


async def _run_examples(
    monkeypatch: pytest.MonkeyPatch,
    search_udm_return: dict | None = None,
    *,
    search_udm_error: Exception | None = None,
    interactive_query: str = "suspicious activity",
) -> None:
    """Run security_examples with live search_security_events and stubbed sibling tools."""
    module = _load_example()
    monkeypatch.setattr("builtins.input", lambda _prompt="": interactive_query)
    for tool_name in UNRELATED_TOOLS:
        monkeypatch.setattr(module, tool_name, AsyncMock(return_value={}))

    chronicle = MagicMock()
    chronicle.translate_nl_to_udm.return_value = (
        'metadata.event_type = "NETWORK_CONNECTION"'
    )
    if search_udm_error is not None:
        chronicle.search_udm.side_effect = search_udm_error
    else:
        chronicle.search_udm.return_value = search_udm_return

    with patch(
        "secops_mcp.tools.security_events.get_chronicle_client",
        return_value=chronicle,
    ):
        await module.security_examples(PROJECT_ID, CUSTOMER_ID, "us")


@pytest.mark.asyncio
async def test_security_examples_unpacks_nested_udm_events(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Examples 1, 6, and 7 unpack the nested events dict and Chronicle udm payload."""
    await _run_examples(
        monkeypatch,
        {
            "events": [_make_udm_event()],
            "total_events": 1,
            "more_data_available": False,
        },
    )

    out = capsys.readouterr().out
    ex1 = _section(out, "Example 1:", "Example 2:")
    ex6 = _section(out, "Example 6:", "Example 7:")
    ex7 = _section(out, "Example 7:", "Example 8:")

    assert "Found 1 events, showing details for 1 events:" in ex1
    assert "Time: 2026-01-01T00:00:00Z" in ex1
    assert "Type: NETWORK_CONNECTION" in ex1
    assert "Source IP: 10.0.0.1" in ex1
    assert "Source Port: 12345" in ex1
    assert "Target IP: 8.8.8.8" in ex1
    assert "Target Port: 443" in ex1
    assert "Protocol: TCP" in ex1
    assert "Application: HTTPS" in ex1

    assert "Found 1 events, showing details for 1 events:" in ex6
    assert "Source IP: 10.0.0.1" in ex6
    assert "Target IP: 8.8.8.8" in ex6

    assert "Found 1 events, showing 1 events" in ex7
    assert "Time: 2026-01-01T00:00:00Z" in ex7
    assert "Type: NETWORK_CONNECTION" in ex7


@pytest.mark.asyncio
async def test_security_examples_handles_empty_results(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Empty search results print 0 events without errors or crashes."""
    await _run_examples(monkeypatch, {"events": [], "total_events": 0})

    out = capsys.readouterr().out
    assert "Found 0 events, showing details for 0 events:" in _section(
        out, "Example 1:", "Example 2:"
    )
    assert "Found 0 events, showing 0 events" in _section(
        out, "Example 7:", "Example 8:"
    )
    assert "Error searching events:" not in out


@pytest.mark.asyncio
async def test_security_examples_surfaces_search_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Errors returned by search_security_events are printed rather than reported as 0 events."""
    await _run_examples(monkeypatch, search_udm_error=RuntimeError("API unavailable"))

    out = capsys.readouterr().out
    for start, end in (
        ("Example 1:", "Example 2:"),
        ("Example 6:", "Example 7:"),
        ("Example 7:", "Example 8:"),
    ):
        section = _section(out, start, end)
        assert "Error searching events: API unavailable" in section
        assert "Found 0 events" not in section


@pytest.mark.asyncio
async def test_security_examples_slices_nl_events_to_first_three(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Example 6 caps displayed events at 3 per query even when more are returned."""
    events = [_make_udm_event(timestamp=f"2026-01-01T00:00:0{i}Z") for i in range(1, 5)]
    await _run_examples(monkeypatch, {"events": events, "total_events": 4})

    out = capsys.readouterr().out
    ex6 = _section(out, "Example 6:", "Example 7:")
    ex7 = _section(out, "Example 7:", "Example 8:")

    assert "Found 4 events, showing details for 4 events:" in ex6
    assert "Event 3:" in ex6
    assert "Event 4:" not in ex6
    assert "Event 4:" in ex7


def test_extract_events_fallbacks() -> None:
    """_extract_events derives count from list length when omitted and guards bad payloads."""
    module = _load_example()
    sample = [_make_udm_event(), _make_udm_event()]

    assert module._extract_events({"events": {"events": sample}}) == (2, sample, None)
    assert module._extract_events({"events": {"events": "not-a-list"}}) == (0, [], None)
    assert module._extract_events({"events": None}) == (0, [], None)
    assert module._extract_events(
        {"events": {"error": "boom", "events": [], "total_events": 0}}
    ) == (0, [], "boom")

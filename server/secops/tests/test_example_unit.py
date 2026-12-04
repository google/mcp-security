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
"""Unit tests for security_examples() in example.py."""

import importlib.util
import pathlib
from unittest.mock import MagicMock, patch

import pytest

EXAMPLE_PATH = pathlib.Path(__file__).resolve().parent.parent / "example.py"
PROJECT_ID = "example-project"
CUSTOMER_ID = "00000000-0000-4000-8000-000000000000"


def _load_example():
    spec = importlib.util.spec_from_file_location("secops_example_runtime", EXAMPLE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_udm_event(
    timestamp: str = "2026-01-01T00:00:00Z",
    event_type: str = "NETWORK_CONNECTION",
    src_ip: str = "10.0.0.1",
    dst_ip: str = "8.8.8.8",
) -> dict:
    return {
        "event": {
            "metadata": {
                "eventTimestamp": timestamp,
                "eventType": event_type,
            },
            "principal": {"ip": [src_ip], "port": 12345},
            "target": {"ip": [dst_ip], "port": 443},
            "network": {"ipProtocol": "TCP", "application_protocol": "HTTPS"},
        }
    }


def _make_mock_chronicle(search_udm_return: dict) -> MagicMock:
    client = MagicMock()
    client.translate_nl_to_udm.return_value = 'metadata.event_type = "NETWORK_CONNECTION"'
    client.search_udm.return_value = search_udm_return
    client.get_alerts.return_value = {"alerts": {"alerts": []}}
    client.summarize_entity.return_value = MagicMock(
        primary_entity=None, related_entities=[], alerts=[], prevalence=[], timeline=None
    )
    client.list_rules.return_value = {"rules": []}
    client.list_iocs.return_value = {"matches": []}
    client.search_rules.return_value = {"rules": []}
    return client


async def _run_examples_with_chronicle(
    monkeypatch: pytest.MonkeyPatch,
    chronicle_client: MagicMock,
    interactive_query: str = "suspicious activity",
) -> None:
    module = _load_example()
    monkeypatch.setattr("builtins.input", lambda _prompt="": interactive_query)

    with (
        patch(
            "secops_mcp.tools.security_events.get_chronicle_client",
            return_value=chronicle_client,
        ),
        patch(
            "secops_mcp.tools.security_alerts.get_chronicle_client",
            return_value=chronicle_client,
        ),
        patch(
            "secops_mcp.tools.entity_lookup.get_chronicle_client",
            return_value=chronicle_client,
        ),
        patch(
            "secops_mcp.tools.security_rules.get_chronicle_client",
            return_value=chronicle_client,
        ),
        patch(
            "secops_mcp.tools.ioc_matches.get_chronicle_client",
            return_value=chronicle_client,
        ),
    ):
        await module.security_examples(PROJECT_ID, CUSTOMER_ID, "us")


@pytest.mark.asyncio
async def test_security_examples_unpacks_nested_search_events(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Example 1, 6, and 7 must unpack search_security_events's nested events dict."""
    chronicle = _make_mock_chronicle(
        {
            "events": [_make_udm_event()],
            "total_events": 1,
            "more_data_available": False,
        }
    )

    await _run_examples_with_chronicle(monkeypatch, chronicle)

    out = capsys.readouterr().out
    assert "Found 1 events, showing details for 1 events:" in out
    assert "Found 1 events, showing 1 events" in out
    assert "Time: 2026-01-01T00:00:00Z" in out
    assert "Type: NETWORK_CONNECTION" in out
    assert "Source IP: 10.0.0.1" in out
    assert "Target IP: 8.8.8.8" in out


@pytest.mark.asyncio
async def test_security_examples_handles_empty_search_events(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Empty search_security_events results must report 0 events without crashing."""
    chronicle = _make_mock_chronicle({"events": [], "total_events": 0})

    await _run_examples_with_chronicle(monkeypatch, chronicle)

    out = capsys.readouterr().out
    assert "Found 0 events, showing details for 0 events:" in out
    assert "Found 0 events, showing 0 events" in out


@pytest.mark.asyncio
async def test_security_examples_handles_search_error_response(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Error dicts from search_security_events must not crash the example loop."""
    chronicle = _make_mock_chronicle({"events": [], "total_events": 0})
    chronicle.search_udm.side_effect = RuntimeError("API unavailable")

    await _run_examples_with_chronicle(monkeypatch, chronicle)

    out = capsys.readouterr().out
    assert "Found 0 events, showing details for 0 events:" in out
    assert "Found 0 events, showing 0 events" in out


@pytest.mark.asyncio
async def test_security_examples_slices_nl_events_to_first_three(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Example 6 slices the inner list of events to display at most 3 entries."""
    events = [
        _make_udm_event(timestamp=f"2026-01-01T00:00:0{i}Z") for i in range(1, 5)
    ]
    chronicle = _make_mock_chronicle({"events": events, "total_events": 4})

    await _run_examples_with_chronicle(
        monkeypatch, chronicle, interactive_query=""
    )

    out = capsys.readouterr().out
    assert "Found 4 events, showing details for 4 events:" in out
    nl_section = out.split("Example 6: Natural language security event search", 1)[1]
    assert "Event 3:" in nl_section
    assert "Event 4:" not in nl_section

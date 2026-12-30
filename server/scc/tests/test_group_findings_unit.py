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
"""Unit tests for `group_findings`."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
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

from google.cloud import securitycenter_v2
from google.protobuf import struct_pb2


def _group_result(category: str, count: int) -> securitycenter_v2.GroupResult:
    """A GroupResult carrying a category property and int64 finding count."""
    return securitycenter_v2.GroupResult(
        properties={"category": struct_pb2.Value(string_value=category)},
        count=count,
    )


def _pager(results, next_page_token: str = "", total_size: int | None = None):
    """A group_findings pager serving a single page of GroupResult items."""
    page = SimpleNamespace(
        group_by_results=results,
        next_page_token=next_page_token,
        total_size=len(results) if total_size is None else total_size,
    )
    return SimpleNamespace(pages=[page])


async def _group(
    results=(),
    *,
    next_page_token: str = "",
    total_size: int | None = None,
    pages=None,
    **arguments,
):
    scc_client = MagicMock()
    scc_client.group_findings.return_value = (
        SimpleNamespace(pages=pages)
        if pages is not None
        else _pager(results, next_page_token=next_page_token, total_size=total_size)
    )

    with patch.object(scc_mcp, "scc_client", scc_client):
        async with client_session(scc_mcp.mcp._mcp_server) as client:
            result = await client.call_tool("group_findings", arguments=arguments)

    assert not result.isError, result.content[0].text
    request = (
        scc_client.group_findings.call_args.kwargs["request"]
        if scc_client.group_findings.called
        else None
    )
    return json.loads(result.content[0].text), request


@pytest.mark.asyncio
async def test_groups_sorted_numerically_descending() -> None:
    """GroupResult int64 counts cast to int and sort numerically descending."""
    results = [
        _group_result("MFA_NOT_ENFORCED", 9),
        _group_result("PUBLIC_BUCKET_ACL", 120),
        _group_result("OPEN_FIREWALL", 25),
    ]

    payload, _ = await _group(results, project_id="my-proj", group_by="category")

    assert [g["count"] for g in payload["groups"]] == [120, 25, 9]
    assert all(type(g["count"]) is int for g in payload["groups"])
    assert payload["count"] == 3
    assert payload["total_groups"] == 3
    assert payload["total_findings"] == 154
    assert payload["more_groups_may_exist"] is False


@pytest.mark.asyncio
async def test_truncating_at_max_groups_reports_more_may_exist() -> None:
    """Slicing groups to max_groups must report more_groups_may_exist and full totals."""
    results = [
        _group_result("MFA_NOT_ENFORCED", 9),
        _group_result("PUBLIC_BUCKET_ACL", 120),
        _group_result("OPEN_FIREWALL", 25),
        _group_result("ADMIN_SERVICE_ACCOUNT", 40),
    ]

    payload, _ = await _group(
        results, project_id="my-proj", group_by="category", max_groups=2
    )

    assert [g["count"] for g in payload["groups"]] == [120, 40]
    assert payload["count"] == 2
    assert payload["total_groups"] == 4
    assert payload["total_findings"] == 194
    assert payload["more_groups_may_exist"] is True


@pytest.mark.asyncio
async def test_next_page_token_reports_more_may_exist() -> None:
    """An upstream next_page_token must report more_groups_may_exist."""
    results = [
        _group_result("PUBLIC_BUCKET_ACL", 120),
        _group_result("OPEN_FIREWALL", 25),
    ]

    payload, _ = await _group(
        results,
        project_id="my-proj",
        group_by="category",
        next_page_token="tok-next",
        total_size=10,
    )

    assert payload["count"] == 2
    assert payload["total_groups"] == 10
    assert payload["more_groups_may_exist"] is True


@pytest.mark.asyncio
async def test_scope_parent_paths_and_filter_request() -> None:
    """Organization and folder scopes build canonical v2 parents and filters."""
    _, org_req = await _group(
        [],
        organization_id="123456",
        group_by="severity",
        severity="HIGH OR CRITICAL",
        state=None,
    )
    _, folder_req = await _group([], folder_id="789012", group_by="category")

    assert isinstance(org_req, securitycenter_v2.GroupFindingsRequest)
    assert org_req.parent == "organizations/123456/sources/-/locations/global"
    assert org_req.filter == '(severity="HIGH" OR severity="CRITICAL")'
    assert org_req.page_size == 1000
    assert folder_req.parent == "folders/789012/sources/-/locations/global"


@pytest.mark.asyncio
async def test_invalid_scope_returns_error_without_calling_scc() -> None:
    """Missing or ambiguous scopes return an error without calling SCC."""
    missing_payload, missing_req = await _group([], group_by="category")
    ambiguous_payload, ambiguous_req = await _group(
        [], project_id="my-proj", organization_id="123456", group_by="category"
    )

    assert "error" in missing_payload
    assert missing_req is None
    assert "error" in ambiguous_payload
    assert ambiguous_req is None


@pytest.mark.asyncio
async def test_multi_page_scan_finds_top_groups_across_pages() -> None:
    """Scanning across pages finds large groups on later pages before sorting."""
    page_1 = SimpleNamespace(
        group_by_results=[_group_result(f"CAT_{i}", 1) for i in range(1000)],
        next_page_token="p2",
        total_size=1001,
    )
    page_2 = SimpleNamespace(
        group_by_results=[_group_result("BIG_CAT", 500)],
        next_page_token="",
        total_size=1001,
    )

    payload, _ = await _group(
        pages=[page_1, page_2],
        organization_id="123456",
        group_by="resource_name",
        max_groups=3,
    )

    assert [g["count"] for g in payload["groups"]] == [500, 1, 1]
    assert payload["count"] == 3
    assert payload["groups_scanned"] == 1001
    assert payload["total_groups"] == 1001
    assert payload["total_findings"] == 1500
    assert payload["more_groups_may_exist"] is True


@pytest.mark.asyncio
async def test_unset_proto_total_size_falls_back_to_scanned_count() -> None:
    """Proto3 default total_size (0) falls back to the number of scanned groups."""
    response_pb = securitycenter_v2.GroupFindingsResponse(
        group_by_results=[
            _group_result("PUBLIC_BUCKET_ACL", 12),
            _group_result("OPEN_FIREWALL", 5),
        ]
    )
    assert response_pb.total_size == 0

    payload, _ = await _group(
        pages=[response_pb], project_id="my-proj", group_by="category"
    )

    assert payload["groups_scanned"] == 2
    assert payload["total_groups"] == 2
    assert payload["total_findings"] == 17


@pytest.mark.asyncio
async def test_fetch_limit_caps_scan_and_reports_more_may_exist() -> None:
    """Scanning stops at the 10,000-group fetch_limit without pulling an 11th page."""
    pages_yielded = 0

    def _page_gen():
        nonlocal pages_yielded
        for page_idx in range(12):
            pages_yielded += 1
            if pages_yielded > 10:
                raise AssertionError("Fetched past fetch_limit")
            yield SimpleNamespace(
                group_by_results=[
                    _group_result(f"CAT_{page_idx}_{i}", 1) for i in range(1000)
                ],
                next_page_token=f"tok-{page_idx + 1}",
                total_size=12_000,
            )

    payload, _ = await _group(
        pages=_page_gen(), organization_id="123456", group_by="resource_name"
    )

    assert pages_yielded == 10
    assert payload["groups_scanned"] == 10_000
    assert payload["total_groups"] == 12_000
    assert payload["more_groups_may_exist"] is True

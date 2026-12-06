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
"""`search_findings_by_compliance` must report a truncated result set."""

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


def _result(index: int, standard: str):
    """A ListFindingsResult carrying one finding of the given standard."""
    finding = securitycenter_v2.Finding(
        name=f"projects/my-proj/sources/-/locations/global/findings/f{index}",
        category="PUBLIC_BUCKET_ACL",
        description="A finding.",
        compliances=[
            securitycenter_v2.Compliance(
                standard=standard, version="1.3.0", ids=["1.5"]
            )
        ],
    )
    return securitycenter_v2.ListFindingsResponse.ListFindingsResult(finding=finding)


def _pager(results, per_page=5):
    """A list_findings pager that serves `results` in pages of `per_page`."""
    pages = [
        SimpleNamespace(list_findings_results=results[i : i + per_page])
        for i in range(0, len(results), per_page)
    ]
    return SimpleNamespace(pages=pages)


async def _search(results, **arguments):
    scc_client = MagicMock()
    scc_client.list_findings.return_value = _pager(results)

    with patch.object(scc_mcp, "scc_client", scc_client):
        async with client_session(scc_mcp.mcp._mcp_server) as client:
            result = await client.call_tool(
                "search_findings_by_compliance",
                arguments={"project_id": "my-proj", **arguments},
            )

    assert not result.isError, result.content[0].text
    return json.loads(result.content[0].text)


@pytest.mark.asyncio
async def test_truncated_scan_reports_more_may_exist() -> None:
    """Stopping at the scan limit with room left in the page must not claim completeness."""
    # 25 findings, only the first matches "cis"; max_findings=2 scans at most 20.
    results = [_result(0, "cis")] + [_result(i, "pci dss") for i in range(1, 25)]

    payload = await _search(results, compliance_standard="cis", max_findings=2)

    assert payload["count"] == 1
    assert payload["scanned_count"] == 20
    assert payload["more_findings_may_exist"] is True


@pytest.mark.asyncio
async def test_hitting_max_findings_reports_more_may_exist() -> None:
    """Stopping because max_findings is full must not claim completeness either."""
    results = [_result(i, "cis") for i in range(25)]

    payload = await _search(results, compliance_standard="cis", max_findings=2)

    assert payload["count"] == 2
    assert payload["more_findings_may_exist"] is True


@pytest.mark.asyncio
async def test_exhausted_scan_reports_no_more() -> None:
    """A scan that runs out of findings before either limit is complete."""
    results = [_result(i, "cis") for i in range(3)]

    payload = await _search(results, compliance_standard="cis", max_findings=10)

    assert payload["count"] == 3
    assert payload["scanned_count"] == 3
    assert payload["more_findings_may_exist"] is False

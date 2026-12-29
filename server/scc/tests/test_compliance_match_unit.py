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
"""`search_findings_by_compliance` must match standard, version and control ID
against the same compliance entry of a finding."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

mcp_memory = pytest.importorskip("mcp.shared.memory")
client_session = mcp_memory.create_connected_server_and_client_session

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# scc_mcp builds both Google Cloud clients at import time; patch them so the
# import stays fast and offline.
with (
    patch("google.cloud.securitycenter_v2.SecurityCenterClient"),
    patch("google.cloud.asset_v1.AssetServiceClient"),
):
    import scc_mcp

from google.cloud import securitycenter_v2

# One finding mapped to two different controls of two different standards.
TWO_ENTRIES = [
    ("CIS Google Cloud Platform Foundation", "1.0", ["2.1"]),
    ("PCI DSS", "1.3.0", ["1.5"]),
]


def _result(compliances):
  finding = securitycenter_v2.Finding(
      name="projects/my-proj/sources/1/locations/global/findings/f1",
      category="PUBLIC_BUCKET_ACL",
      description="A finding.",
      compliances=[
          securitycenter_v2.Compliance(standard=s, version=v, ids=ids)
          for s, v, ids in compliances
      ],
  )
  return securitycenter_v2.ListFindingsResponse.ListFindingsResult(finding=finding)


async def _count(compliances, **arguments) -> int:
  scc_client = MagicMock()
  scc_client.list_findings.return_value = SimpleNamespace(
      pages=[SimpleNamespace(list_findings_results=[_result(compliances)])]
  )
  with patch.object(scc_mcp, "scc_client", scc_client):
    async with client_session(scc_mcp.mcp._mcp_server) as client:
      result = await client.call_tool(
          "search_findings_by_compliance",
          arguments={"project_id": "my-proj", **arguments},
      )
  assert not result.isError, result.content[0].text
  return json.loads(result.content[0].text)["count"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        # Standard from one entry, version and control from the other.
        {"compliance_standard": "CIS", "compliance_version": "1.3.0", "compliance_id": "1.5"},
        {"compliance_standard": "CIS", "compliance_id": "1.5"},
        {"compliance_standard": "PCI", "compliance_version": "1.0"},
        {"compliance_version": "1.0", "compliance_id": "1.5"},
    ],
)
async def test_filters_spread_over_entries_do_not_match(arguments) -> None:
  assert await _count(TWO_ENTRIES, **arguments) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        {"compliance_standard": "CIS", "compliance_version": "1.0", "compliance_id": "2.1"},
        {"compliance_standard": "pci dss", "compliance_version": "1.3.0", "compliance_id": "1.5"},
        {"compliance_standard": "cis google", "compliance_id": "2.1"},
        {"compliance_version": "1.3.0", "compliance_id": "1.5"},
    ],
)
async def test_filters_on_one_entry_match(arguments) -> None:
  assert await _count(TWO_ENTRIES, **arguments) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments,expected",
    [
        ({"compliance_standard": "PCI"}, 1),
        ({"compliance_id": "2.1"}, 1),
        ({"compliance_id": "9.9"}, 0),
        ({"compliance_standard": "NIST"}, 0),
    ],
)
async def test_single_filter_behaviour_unchanged(arguments, expected) -> None:
  assert await _count(TWO_ENTRIES, **arguments) == expected

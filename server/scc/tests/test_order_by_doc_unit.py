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
"""The `search_findings` description must only suggest `order_by` fields that
the ListFindings API supports."""

import inspect
import re
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

mcp_memory = pytest.importorskip("mcp.shared.memory")
client_session = mcp_memory.create_connected_server_and_client_session

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

with (
    patch("google.cloud.securitycenter_v2.SecurityCenterClient"),
    patch("google.cloud.asset_v1.AssetServiceClient"),
):
    import scc_mcp

from google.cloud.securitycenter_v2.types import securitycenter_service


def _supported_order_by_fields() -> set[str]:
  """The sort fields listed in the installed ListFindingsRequest docs."""
  doc = inspect.getdoc(securitycenter_service.ListFindingsRequest)
  match = re.search(
      r"order_by \(str\):.*?The following fields are supported:\s*(.*?)\n\s*\w+ \(",
      doc,
      re.DOTALL,
  )
  assert match, "ListFindingsRequest docs no longer list the order_by fields"
  return set(match.group(1).split())


async def _description() -> str:
  async with client_session(scc_mcp.mcp._mcp_server) as client:
    tools = await client.list_tools()
  return next(t.description for t in tools.tools if t.name == "search_findings")


@pytest.mark.asyncio
async def test_described_order_by_fields_are_supported() -> None:
  description = await _description()
  section = description[description.index("order_by (optional)"):]
  listed = re.search(r"Supported fields: (.*?) \(e\.g\.", section, re.DOTALL)
  assert listed, section
  fields = {f.strip() for f in listed.group(1).replace("\n", " ").split(",")}

  assert fields == _supported_order_by_fields()
  assert "severity desc" not in description
  assert "create_time desc" not in description

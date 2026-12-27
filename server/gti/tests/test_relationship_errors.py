# Copyright 2025 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""A VirusTotal API error on a relationship request is returned as an error
dict, like fetch_object does, instead of "unhandled errors in a TaskGroup"."""

import json
import logging
from unittest.mock import MagicMock

import aiohttp
import mcp
import pytest
import vt
from mcp.shared.memory import (
    create_connected_server_and_client_session as client_session,
)

from gti_mcp import tools, utils
from gti_mcp.server import server


def _error(code: str, message: str) -> dict:
  return {"error": {"code": code, "message": message}}


RELATIONSHIP_TOOLS = [
    (
        "get_entities_related_to_a_file",
        {"hash": "relerr0file", "relationship_name": "contacted_domains", "descriptors_only": True},
        "/api/v3/files/relerr0file/relationship/contacted_domains",
    ),
    (
        "get_entities_related_to_a_domain",
        {"domain": "relerr.example.com", "relationship_name": "resolutions", "descriptors_only": True},
        "/api/v3/domains/relerr.example.com/relationship/resolutions",
    ),
    (
        "get_entities_related_to_an_ip_address",
        {"ip_address": "192.0.2.77", "relationship_name": "resolutions", "descriptors_only": True},
        "/api/v3/ip_addresses/192.0.2.77/relationship/resolutions",
    ),
    (
        "get_entities_related_to_an_url",
        {"url": "http://relerr.example.com/", "relationship_name": "downloaded_files", "descriptors_only": True},
        f"/api/v3/urls/{tools.url_to_base64('http://relerr.example.com/')}/relationship/downloaded_files",
    ),
    (
        "get_entities_related_to_a_collection",
        {"id": "relerr-collection", "relationship_name": "files", "descriptors_only": True},
        "/api/v3/collections/relerr-collection/relationship/files",
    ),
    (
        "get_entities_related_to_a_hunting_ruleset",
        {"ruleset_id": "relerr-ruleset", "relationship_name": "hunting_notification_files"},
        "/api/v3/intelligence/hunting_rulesets/relerr-ruleset/relationship/hunting_notification_files",
    ),
    (
        "get_threat_profile_recommendations",
        {"profile_id": "relerr-profile"},
        "/api/v3/threat_profiles/relerr-profile/relationship/recommendations",
    ),
]


@pytest.mark.asyncio(loop_scope="session")
@pytest.mark.parametrize(
    "status,code,message",
    [
        (404, "NotFoundError", 'Resource "x" not found'),
        (403, "ForbiddenError", "You are not allowed to perform the requested operation"),
        (429, "QuotaExceededError", "Quota exceeded"),
    ],
)
@pytest.mark.parametrize("tool_name,arguments,endpoint", RELATIONSHIP_TOOLS)
async def test_relationship_api_error_is_returned_as_error_dict(
    make_httpserver_ipv4, tool_name, arguments, endpoint, status, code, message
):
  make_httpserver_ipv4.expect_oneshot_request(endpoint, method="GET").respond_with_json(
      _error(code, message), status=status
  )

  async with client_session(server._mcp_server) as client:
    result = await client.call_tool(tool_name, arguments=arguments)

  expected = {"error": f"VirusTotal API Error: {code} - {message}"}
  assert isinstance(result, mcp.types.CallToolResult)
  assert result.isError is False
  assert result.structuredContent == {"result": expected}
  assert json.loads(result.content[0].text) == expected
  assert "TaskGroup" not in result.content[0].text


def _client_with_results(results: dict) -> MagicMock:
  """A vt.Client whose iterator yields the objects, or raises the error, given
  for the last path segment of the requested endpoint."""
  client = MagicMock(spec=vt.Client)

  def iterator(endpoint, params=None, limit=None):
    outcome = results[endpoint.rsplit("/", 1)[-1]]

    async def gen():
      if isinstance(outcome, BaseException):
        raise outcome
      for obj in outcome:
        yield obj

    return gen()

  client.iterator = iterator
  return client


def _obj(obj_id: str) -> vt.Object:
  return vt.Object("domain", obj_id, {"foo": "bar"})


@pytest.mark.asyncio
async def test_one_failed_relationship_keeps_the_others(caplog):
  client = _client_with_results(
      {
          "resolutions": [_obj("a.example.com")],
          "subdomains": vt.error.APIError("ForbiddenError", "Not allowed"),
      }
  )

  with caplog.at_level(logging.WARNING, logger="gti_mcp.utils"):
    data = await utils.fetch_object_relationships(
        client, "domains", "example.com", ["resolutions", "subdomains"]
    )

  assert [o["id"] for o in data["resolutions"]] == ["a.example.com"]
  assert data["subdomains"] == {"error": "VirusTotal API Error: ForbiddenError - Not allowed"}
  assert any(
      rec.name == "gti_mcp.utils"
      and "VirusTotal API Error fetching subdomains of domains example.com: "
      "ForbiddenError - Not allowed" in rec.getMessage()
      for rec in caplog.records
  )


@pytest.mark.asyncio
async def test_single_pass_iterator_relationships_not_dropped():
  client = _client_with_results(
      {
          "resolutions": [_obj("a.example.com")],
          "subdomains": vt.error.APIError("NotFoundError", "Missing"),
      }
  )

  data = await utils.fetch_object_relationships(
      client, "domains", "example.com", (r for r in ("resolutions", "subdomains"))
  )

  assert [o["id"] for o in data["resolutions"]] == ["a.example.com"]
  assert data["subdomains"] == {
      "error": "VirusTotal API Error: NotFoundError - Missing"
  }


@pytest.mark.asyncio
async def test_successful_relationships_unchanged():
  client = _client_with_results({"resolutions": [_obj("a.example.com"), _obj("b.example.com")]})

  data = await utils.fetch_object_relationships(client, "domains", "example.com", ["resolutions"])

  assert [o["id"] for o in data["resolutions"]] == ["a.example.com", "b.example.com"]


@pytest.mark.asyncio
async def test_transport_error_is_not_reported_as_api_error():
  """Only VirusTotal API errors become error dicts; a connection failure still
  raises, so it cannot read as an empty or partial result."""
  client = _client_with_results({"resolutions": aiohttp.ClientConnectionError("refused")})

  with pytest.raises(aiohttp.ClientConnectionError):
    await utils.fetch_object_relationships(client, "domains", "example.com", ["resolutions"])

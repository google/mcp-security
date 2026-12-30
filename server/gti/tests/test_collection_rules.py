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
"""get_collection_rules returns whole curated rulesets and reports API errors
instead of an empty list, through a real MCP client session."""

from unittest import mock

import mcp
import pytest
import vt
from mcp.shared.memory import (
    create_connected_server_and_client_session as client_session,
)

from gti_mcp import server as server_module
from gti_mcp.server import server

MULTI_RULE_SOURCE = (
    "rule apt_one { condition: true }\n"
    "rule apt_two { condition: false }"
)


def _not_found(what: str) -> dict:
  return {"error": {"code": "NotFoundError", "message": f'{what} not found'}}


def _forbidden() -> dict:
  return {"error": {"code": "ForbiddenError", "message": "You are not allowed to perform the requested operation"}}


def _ruleset(ruleset_id: str, rules: str, names: list[str]) -> dict:
  return {
      "data": {
          "type": "hunting_ruleset",
          "id": ruleset_id,
          "attributes": {"rules": rules, "rule_names": names, "number_of_rules": len(names)},
      }
  }


def _ids_aggregations() -> dict:
  return {
      "data": {
          "id": "x",
          "attributes": {
              "aggregations": {
                  "files": {
                      "crowdsourced_ids_results": [
                          {
                              "id": "ids1",
                              "count": 3,
                              "value": {"message": "IDS Rule 1", "url": "https://ids.example.com", "rule": "alert tcp any any"},
                          }
                      ]
                  }
              }
          },
      }
  }


def _expect(server_, path, body, status=200, query_string=None):
  kwargs = {"method": "GET"}
  if query_string is not None:
    kwargs["query_string"] = query_string
  server_.expect_oneshot_request(path, **kwargs).respond_with_json(body, status=status)


@pytest.fixture(autouse=True)
def fresh_vt_client_per_use(make_httpserver_ipv4):
  """get_collection_rules opens the client several times, and each `async with`
  closes it, so every use needs its own client (as in the real server)."""
  host = f"http://{make_httpserver_ipv4.host}:{make_httpserver_ipv4.port}"
  with mock.patch.object(
      server_module,
      "vt_client_factory",
      side_effect=lambda *_args, **_kwargs: vt.Client("dummy_api_key", host=host),
  ):
    yield


async def _call(arguments: dict):
  async with client_session(server._mcp_server) as client:
    result = await client.call_tool("get_collection_rules", arguments=arguments)
  assert isinstance(result, mcp.types.CallToolResult)
  assert result.isError is False
  return result.structuredContent["result"]


@pytest.mark.asyncio(loop_scope="session")
async def test_multi_rule_ruleset_returns_whole_source(make_httpserver_ipv4):
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-multi/hunting_rulesets", {"data": [{"type": "hunting_ruleset", "id": "rs-multi"}]})
  _expect(make_httpserver_ipv4, "/api/v3/intelligence/hunting_rulesets/rs-multi", _ruleset("rs-multi", MULTI_RULE_SOURCE, ["apt_one", "apt_two"]))

  result = await _call({"collection_id": "cr-multi", "rule_types": ["curated_yara_rule"]})

  assert result == [
      {"rule_type": "curated_yara_rule", "rule_name": "apt_one, apt_two", "rule_content": MULTI_RULE_SOURCE}
  ]


@pytest.mark.asyncio(loop_scope="session")
async def test_single_rule_ruleset_unchanged(make_httpserver_ipv4):
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-single/hunting_rulesets", {"data": [{"type": "hunting_ruleset", "id": "rs-single"}]})
  _expect(make_httpserver_ipv4, "/api/v3/intelligence/hunting_rulesets/rs-single", _ruleset("rs-single", "rule only { condition: true }", ["only"]))

  result = await _call({"collection_id": "cr-single", "rule_types": ["curated_yara_rule"]})

  assert result == [
      {"rule_type": "curated_yara_rule", "rule_name": "only", "rule_content": "rule only { condition: true }"}
  ]


@pytest.mark.asyncio(loop_scope="session")
async def test_unknown_collection_returns_error_not_empty_list(make_httpserver_ipv4):
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-missing", _not_found('Collection "cr-missing"'), status=404, query_string="attributes=aggregations")
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-missing/hunting_rulesets", _not_found('Collection "cr-missing"'), status=404)

  result = await _call({"collection_id": "cr-missing"})

  assert result == {"error": 'API Error: Collection "cr-missing" not found'}


@pytest.mark.asyncio(loop_scope="session")
async def test_curated_only_unknown_collection_returns_error(make_httpserver_ipv4):
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-missing2/hunting_rulesets", _not_found('Collection "cr-missing2"'), status=404)

  result = await _call({"collection_id": "cr-missing2", "rule_types": ["curated_yara_rule"]})

  assert result == {"error": 'API Error: Collection "cr-missing2" not found'}


@pytest.mark.asyncio(loop_scope="session")
async def test_failed_curated_source_keeps_community_rules(make_httpserver_ipv4):
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-partial", _ids_aggregations(), query_string="attributes=aggregations")
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-partial/hunting_rulesets", _forbidden(), status=403)

  result = await _call({"collection_id": "cr-partial", "rule_types": ["crowdsourced_ids", "curated_yara_rule"]})

  assert result == [
      {
          "rule_id": "ids1",
          "rule_name": "IDS Rule 1",
          "rule_source": "https://ids.example.com",
          "rule_content": "alert tcp any any",
          "count": 3,
          "rule_type": "crowdsourced_ids",
      },
      {"rule_type": "curated_yara_rule", "error": "API Error: You are not allowed to perform the requested operation"},
  ]


@pytest.mark.asyncio(loop_scope="session")
async def test_failed_community_source_keeps_curated_rules(make_httpserver_ipv4):
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-partial2", _forbidden(), status=403, query_string="attributes=aggregations")
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-partial2/hunting_rulesets", {"data": [{"type": "hunting_ruleset", "id": "rs-p2"}]})
  _expect(make_httpserver_ipv4, "/api/v3/intelligence/hunting_rulesets/rs-p2", _ruleset("rs-p2", "rule p2 { condition: true }", ["p2"]))

  result = await _call({"collection_id": "cr-partial2"})

  assert result == [
      {"rule_type": "curated_yara_rule", "rule_name": "p2", "rule_content": "rule p2 { condition: true }"},
      {"error": "API Error: You are not allowed to perform the requested operation"},
  ]


@pytest.mark.asyncio(loop_scope="session")
async def test_collection_without_rules_is_still_empty(make_httpserver_ipv4):
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-empty/hunting_rulesets", {"data": []})

  result = await _call({"collection_id": "cr-empty", "rule_types": ["curated_yara_rule"]})

  assert result == []


def _yara_aggregations(*ruleset_ids: str) -> dict:
  return {
      "data": {
          "id": "x",
          "attributes": {
              "aggregations": {
                  "files": {
                      "crowdsourced_yara_results": [
                          {"id": rid, "count": 5, "value": {"ruleset_id": rid}} for rid in ruleset_ids
                      ]
                  }
              }
          },
      }
  }


@pytest.mark.asyncio(loop_scope="session")
async def test_failed_yara_lookup_is_reported_next_to_rules_that_loaded(make_httpserver_ipv4):
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-yara", _yara_aggregations("ry-ok", "ry-bad"), query_string="attributes=aggregations")
  _expect(
      make_httpserver_ipv4,
      "/api/v3/yara_rulesets/ry-ok",
      {"data": {"id": "ry-ok", "attributes": {"name": "Good rules", "source": "https://yara.example.com", "rules": "rule good { condition: true }"}}},
  )
  _expect(make_httpserver_ipv4, "/api/v3/yara_rulesets/ry-bad", _forbidden(), status=403)

  result = await _call({"collection_id": "cr-yara", "rule_types": ["crowdsourced_yara"]})

  assert result == [
      {
          "rule_id": "ry-ok",
          "rule_name": "Good rules",
          "rule_source": "https://yara.example.com",
          "rule_content": "rule good { condition: true }",
          "count": 5,
          "rule_type": "crowdsourced_yara",
      },
      {
          "rule_type": "crowdsourced_yara",
          "error": "YARA ruleset ry-bad: API Error: You are not allowed to perform the requested operation",
      },
  ]


@pytest.mark.asyncio(loop_scope="session")
async def test_failed_sigma_lookup_alone_returns_the_error(make_httpserver_ipv4):
  aggregations = {
      "data": {
          "id": "x",
          "attributes": {
              "aggregations": {
                  "files": {
                      "crowdsourced_sigma_results": [
                          {"id": "sg-missing", "count": 2, "value": {"id": "sg-missing", "title": "Gone"}}
                      ]
                  }
              }
          },
      }
  }
  _expect(make_httpserver_ipv4, "/api/v3/collections/cr-sigma", aggregations, query_string="attributes=aggregations")
  _expect(make_httpserver_ipv4, "/api/v3/sigma_rules/sg-missing", _not_found('Sigma rule "sg-missing"'), status=404)

  result = await _call({"collection_id": "cr-sigma", "rule_types": ["crowdsourced_sigma"]})

  assert result == {"error": 'Sigma rule sg-missing: API Error: Sigma rule "sg-missing" not found'}

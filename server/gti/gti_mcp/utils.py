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
import asyncio
import logging
import vt
import typing

_logger = logging.getLogger(__name__)


async def consume_vt_iterator(
    vt_client: vt.Client, endpoint: str, params: dict | None = None, limit: int = 10):
  """Consumes a vt.Iterator iterator and return the list of objects."""
  res = []
  async for obj in vt_client.iterator(endpoint, params=params, limit=limit):
    res.append(obj)
  return res


async def fetch_object(
    vt_client: vt.Client,
    resource_collection_type: str,
    resource_type: str,
    resource_id: str,
    attributes: list[str] | None = None,
    relationships: list[str] | None = None,
    params: dict[str, typing.Any] | None = None):
  """Fetches objects from Google Threat Intelligence API."""
  logging.info(
      f"Fetching comprehensive {resource_collection_type} "
      f"report for id: {resource_id}")
  
  params = {k: v for k, v in params.items()} if params else {}

  # Retrieve a selection of object attributes and/or relationships.
  if attributes:
    params["attributes"] = ",".join(attributes)
  if relationships:
    params["relationships"] = ",".join(relationships)

  try:
    obj = await vt_client.get_object_async(
        f"/{resource_collection_type}/{resource_id}", params=params)

    if obj.error:
      logging.error(
          f"Error fetching main {resource_type} report for {resource_id}: {obj.error}"
      )
      return {
          "error": f"Failed to get main {resource_type} report: {obj.error}",
          # "details": report.get("details"),
      }
  except vt.error.APIError as e:
    logging.warning(
        f"VirusTotal API Error fetching {resource_type} {resource_id}: {e.code} - {e.message}"
    )
    return {
        "error": f"VirusTotal API Error: {e.code} - {e.message}",
        "details": f"The requested {resource_type} '{resource_id}' could not be found or there was an issue with the API request."
    }
  except Exception as e:
    logging.exception(
        f"Unexpected error fetching {resource_type} {resource_id}: {e}"
    )
    return {"error": "An unexpected internal error occurred."}

  # Build response.
  obj_dict = obj.to_dict()
  obj_dict['id'] = obj.id
  if 'aggregations' in obj_dict['attributes']:
    del obj_dict['attributes']['aggregations']

  logging.info(
      f"Successfully generated concise threat summary for id: {resource_id}")
  return obj_dict


async def fetch_object_relationships(
    vt_client: vt.Client,
    resource_collection_type: str,
    resource_id: str,
    relationships: list[str],
    params: dict[str, typing.Any] | None = None,
    descriptors_only: bool = True,
    limit: int = 10):
  """Fetches the given relationships descriptors from the given object.

  Returns a dict mapping each relationship name to a list of object dicts, or
  `{"error": ...}` when VirusTotal returns a `vt.error.APIError`.
  """
  # If true, returns descriptors instead of full objects.
  descriptors = '/relationship' if descriptors_only else ''
  # Materialize once so single-pass iterators are not exhausted before zip().
  relationship_names = list(relationships)
  # Each relationship is fetched on its own, and an API error is reported in
  # its place, like fetch_object does. Under a TaskGroup one failed request
  # cancelled the others and surfaced only as "unhandled errors in a
  # TaskGroup", which hid the VirusTotal error code and message.
  results = await asyncio.gather(
      *(
          consume_vt_iterator(
              vt_client,
              f"/{resource_collection_type}/{resource_id}"
              f"{descriptors}/{rel_name}", params=params, limit=limit)
          for rel_name in relationship_names
      ),
      return_exceptions=True,
  )

  data = {}
  for name, items in zip(relationship_names, results, strict=True):
    if isinstance(items, vt.error.APIError):
      _logger.warning(
          "VirusTotal API Error fetching %s of %s %s: %s - %s",
          name,
          resource_collection_type,
          resource_id,
          items.code,
          items.message,
      )
      data[name] = {"error": f"VirusTotal API Error: {items.code} - {items.message}"}
      continue
    if isinstance(items, BaseException):
      raise items
    data[name] = []
    for obj in items:
      obj_dict = obj.to_dict()
      if 'aggregations' in obj_dict['attributes']:
        del obj_dict['attributes']['aggregations']
      data[name].append(obj_dict)

  return data


def sanitize_response(data: typing.Any) -> typing.Any:
  """Removes empty dictionaries, lists and strings recursively from a response.

  A container that is left empty keeps its own type, so a tool returning a
  list of relationship descriptors still returns a list when every descriptor
  is dropped, rather than None.
  """
  sanitized = _sanitize(data)
  if sanitized is not None:
    return sanitized
  if isinstance(data, dict):
    return {}
  if isinstance(data, list):
    return []
  return None


def _sanitize(data: typing.Any) -> typing.Any:
  """Returns data without its empty members, or None when none are left.

  Reporting an emptied container as None is what lets the caller above drop
  it from the dictionary or list that holds it, which is the whole point of
  sanitizing: a GTI object carries many branches the API fills in as {} or
  [], and every one of them costs the model context to read.
  """
  if isinstance(data, dict):
    sanitized_dict = {}
    for key, value in data.items():
      sanitized_value = _sanitize(value)
      if sanitized_value is not None:
        sanitized_dict[key] = sanitized_value
    return sanitized_dict or None
  elif isinstance(data, list):
    sanitized_list = []
    for item in data:
      sanitized_item = _sanitize(item)
      if sanitized_item is not None:
        sanitized_list.append(sanitized_item)
    return sanitized_list or None
  elif isinstance(data, str):
    return data if data else None
  else:
    return data


def parse_collection_commonalities(data: dict) -> str:
    """
    Converts a dictionary from a JSON file to a markdown string.
    """
    markdown_string = ""
    collection_id = data.get("id", "N/A")
    markdown_string += f"# Commonalities for {collection_id}\n\n"

    aggregations = data.get("attributes", {}).get("aggregations", {})
    for ioc_type, features in aggregations.items():
        # Replace underscores in ioc_type
        formatted_ioc_type = ioc_type.replace('_', ' ')
        markdown_string += f"## {formatted_ioc_type} commonalities\n\n"
        
        for feature_type, feature_list in features.items():
            if isinstance(feature_list, list):
                # Replace underscores in feature_type
                formatted_feature_type = feature_type.replace('_', ' ')
                markdown_string += f"### {formatted_feature_type}\n"
                
                for item in feature_list:
                    value = item.get("value", "N/A")
                    if isinstance(value, dict):
                        value = value.get("id", "N/A")
                    count = item.get("count", "N/A")
                    prevalence = item.get("prevalence", "N/A")
                    
                    if prevalence != "N/A" and float(prevalence) != 0:
                        markdown_string += f"- {count} matches of {value} with a prevalence of {prevalence:.8g}\n"
                    else:
                        markdown_string += f"- {count} matches of {value}\n"
                markdown_string += "\n"

    return markdown_string


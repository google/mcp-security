# Copyright 2026 Google LLC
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
"""Annotation for optional string tool parameters."""

import json
from typing import Annotated, Any

from pydantic import WithJsonSchema, WrapValidator


def _accept_none_and_json_text(value: Any, handler: Any) -> Any:
    """Validate a `str` parameter that may also be null.

    Returns None for null and hands every string to the plain `str` validator
    unchanged. A dict or list is re-encoded as JSON text first. That only
    happens when the client sent a raw object, or on older `mcp` 1.x releases
    (such as 1.9.x and 1.10.x, since pyproject allows `mcp[cli]>=1.4.1,<2.0`)
    whose FastMCP decodes JSON objects and arrays even for an exact `str`
    annotation, so the original text is already gone by the time it gets here.

    Raises:
        ValueError: If a dict or list cannot be encoded as strict JSON, for
            example it holds NaN or an object that is not JSON serializable.
            Pydantic reports this as a ValidationError.
    """
    if value is None:
        return None
    if isinstance(value, dict | list):
        try:
            value = json.dumps(value, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as e:
            raise ValueError(f"value cannot be encoded as JSON text: {e}") from e
    return handler(value)


# An optional string parameter.
#
# The annotation is exactly `str`, with null handling and the advertised schema
# supplied as metadata. FastMCP's `pre_parse_json` decodes a JSON-looking
# string argument unless the parameter is annotated exactly `str`, and it
# re-encodes the result, which would change the text (duplicate keys, number
# precision, key order, float formatting, escapes, surrounding whitespace) or
# reject it (NaN, Infinity). With an exact `str` annotation the text reaches
# the tool verbatim, including the string "null", which stays a string.
OptionalStr = Annotated[
    str,
    WrapValidator(_accept_none_and_json_text),
    WithJsonSchema({"anyOf": [{"type": "string"}, {"type": "null"}]}),
]

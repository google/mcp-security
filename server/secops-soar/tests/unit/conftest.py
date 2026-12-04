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

import pytest
import pytest_asyncio


@pytest_asyncio.fixture(loop_scope="session", autouse=True)
async def setup_bindings():
    """Overrides tests/conftest.py's fixture: these unit tests mock
    bindings/http_client directly and must not require real SOAR
    credentials or network access."""
    yield


@pytest.fixture(scope="session")
def requires_verbatim_str() -> None:
    """Skips tests that need JSON text to reach an exact `str` parameter verbatim.

    pyproject allows `mcp[cli]>=1.4.1,<2.0`. Older 1.x releases decode JSON
    objects and arrays even for a parameter annotated exactly `str`, so the
    original text is gone before validation. Those releases cannot pass the
    byte-for-byte assertions, so they are skipped there.
    """
    from mcp.server.fastmcp.utilities.func_metadata import func_metadata

    from secops_soar_mcp.utils.optional_str import OptionalStr

    def probe(value: OptionalStr = None) -> None: ...

    text = '{"a":1,"a":2}'
    parsed = func_metadata(probe).pre_parse_json({"value": text})
    if parsed["value"] != text:
        pytest.skip("installed mcp decodes JSON text even for an exact `str` parameter")

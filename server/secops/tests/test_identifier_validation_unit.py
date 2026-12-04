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
"""Unit tests for Chronicle client parameter resolution, regions, and identifier validation."""

import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests
from google.auth.credentials import Credentials
from google.auth.transport.requests import AuthorizedSession

# Ensure server/secops is in sys.path to import secops_mcp
current_dir = os.path.dirname(os.path.abspath(__file__))
server_secops_dir = os.path.dirname(current_dir)
if server_secops_dir not in sys.path:
    sys.path.append(server_secops_dir)

try:
    import secops  # noqa: F401
except ImportError:
    mock_secops = MagicMock()
    sys.modules["secops"] = mock_secops
    sys.modules["secops.chronicle"] = MagicMock()
    sys.modules["secops.exceptions"] = MagicMock()

try:
    import mcp  # noqa: F401
except ImportError:
    mock_mcp = MagicMock()
    sys.modules["mcp"] = mock_mcp
    sys.modules["mcp.server"] = MagicMock()
    sys.modules["mcp.server.fastmcp"] = MagicMock()

    def _tool_decorator(*args: Any, **kwargs: Any) -> Callable[[Any], Any]:
        def _wrapper(func: Any) -> Any:
            return func

        return _wrapper

    mock_fastmcp = MagicMock()
    mock_fastmcp.tool.side_effect = _tool_decorator
    sys.modules["mcp.server.fastmcp"].FastMCP.return_value = mock_fastmcp

import secops_mcp.server as server_mod
import secops_mcp.tools as tools_pkg
from secops_mcp.tools import (
    curated_rules_management,
    data_table_management,
    feed_management,
    investigation_management,
    log_ingestion,
    parser_management,
    reference_list_management,
    rule_exclusions,
    security_alerts,
    security_events,
    security_rules,
    stats,
    watchlist_management,
)

CONFIGURED_PROJECT_ID = "chronicle-prod-proj-01"
CONFIGURED_CUSTOMER_ID = "a1b2c3d4-e5f6-4321-abcd-ef1234567890"
CONFIGURED_REGION = "us"

SECONDARY_PROJECT_ID = "chronicle-alt-proj-99"
SECONDARY_CUSTOMER_ID = "b2c3d4e5-f6a7-4321-abcd-1234567890ab"
SECONDARY_REGION = "europe-west2"

SAMPLE_YARA_RULE = """rule test_rule {
    meta:
        description = "Test rule"
    events:
        $e.metadata.event_type = "USER_LOGIN"
    condition:
        $e
}"""


@pytest.fixture
def configured_tenant_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Configure clean default Chronicle settings in environment."""
    monkeypatch.setenv("CHRONICLE_PROJECT_ID", CONFIGURED_PROJECT_ID)
    monkeypatch.setenv("CHRONICLE_CUSTOMER_ID", CONFIGURED_CUSTOMER_ID)
    monkeypatch.setenv("CHRONICLE_REGION", CONFIGURED_REGION)
    monkeypatch.delenv("CHRONICLE_ALLOW_TENANT_OVERRIDE", raising=False)
    monkeypatch.delenv("SECOPS_SA_PATH", raising=False)


# ---------------------------------------------------------------------------
# 1. Configured tenant pinning, parameter-only mode, and opt-in overrides
# ---------------------------------------------------------------------------


def test_get_chronicle_client_uses_configured_defaults_and_matching_values(
    configured_tenant_env: None,
) -> None:
    """Omitting, passing empty, or echoing configured env values succeeds."""
    mock_secops_instance = MagicMock()
    mock_chronicle = MagicMock()
    mock_secops_instance.chronicle.return_value = mock_chronicle

    with patch.object(
        server_mod, "SecOpsClient", return_value=mock_secops_instance
    ) as mock_cls:
        result_none = server_mod.get_chronicle_client()
        result_empty = server_mod.get_chronicle_client(
            project_id="", customer_id="", region=""
        )
        result_matching = server_mod.get_chronicle_client(
            project_id=CONFIGURED_PROJECT_ID,
            customer_id=CONFIGURED_CUSTOMER_ID,
            region=CONFIGURED_REGION,
        )

    assert result_none is mock_chronicle
    assert result_empty is mock_chronicle
    assert result_matching is mock_chronicle
    assert mock_cls.call_count == 3
    for call in mock_secops_instance.chronicle.call_args_list:
        assert call.kwargs == {
            "customer_id": CONFIGURED_CUSTOMER_ID,
            "project_id": CONFIGURED_PROJECT_ID,
            "region": CONFIGURED_REGION,
        }


@pytest.mark.parametrize(
    ("override_kwargs", "param_name"),
    [
        ({"customer_id": SECONDARY_CUSTOMER_ID}, "customer_id"),
        ({"project_id": SECONDARY_PROJECT_ID}, "project_id"),
        ({"region": SECONDARY_REGION}, "region"),
    ],
)
@pytest.mark.parametrize(
    "toggle_val",
    [None, "", "false", "0", "1", "yes"],
)
def test_get_chronicle_client_rejects_overrides_when_pinned_by_default(
    configured_tenant_env: None,
    monkeypatch: pytest.MonkeyPatch,
    override_kwargs: dict[str, str],
    param_name: str,
    toggle_val: str | None,
) -> None:
    """Configured env settings reject non-matching overrides unless explicitly enabled."""
    if toggle_val is None:
        monkeypatch.delenv("CHRONICLE_ALLOW_TENANT_OVERRIDE", raising=False)
    else:
        monkeypatch.setenv("CHRONICLE_ALLOW_TENANT_OVERRIDE", toggle_val)

    with (
        patch.object(server_mod, "SecOpsClient") as mock_cls,
        pytest.raises(
            ValueError,
            match=(
                f"Overriding configured {param_name} is not permitted unless "
                "CHRONICLE_ALLOW_TENANT_OVERRIDE=true is set"
            ),
        ),
    ):
        server_mod.get_chronicle_client(**override_kwargs)

    mock_cls.assert_not_called()


@pytest.mark.parametrize(
    ("override_kwargs", "expected_kwargs"),
    [
        (
            {"customer_id": SECONDARY_CUSTOMER_ID},
            {
                "customer_id": SECONDARY_CUSTOMER_ID,
                "project_id": CONFIGURED_PROJECT_ID,
                "region": CONFIGURED_REGION,
            },
        ),
        (
            {"project_id": SECONDARY_PROJECT_ID},
            {
                "customer_id": CONFIGURED_CUSTOMER_ID,
                "project_id": SECONDARY_PROJECT_ID,
                "region": CONFIGURED_REGION,
            },
        ),
        (
            {"project_id": "123456789012"},
            {
                "customer_id": CONFIGURED_CUSTOMER_ID,
                "project_id": "123456789012",
                "region": CONFIGURED_REGION,
            },
        ),
        (
            {
                "project_id": "domain.example:valid-proj-1",
                "customer_id": "a1b2c3d4e5f64321abcdef1234567890",
                "region": SECONDARY_REGION,
            },
            {
                "customer_id": "a1b2c3d4e5f64321abcdef1234567890",
                "project_id": "domain.example:valid-proj-1",
                "region": SECONDARY_REGION,
            },
        ),
    ],
)
def test_get_chronicle_client_allows_valid_per_call_overrides_when_opted_in(
    configured_tenant_env: None,
    monkeypatch: pytest.MonkeyPatch,
    override_kwargs: dict[str, str],
    expected_kwargs: dict[str, str],
) -> None:
    """Valid per-call overrides succeed when CHRONICLE_ALLOW_TENANT_OVERRIDE=true."""
    monkeypatch.setenv("CHRONICLE_ALLOW_TENANT_OVERRIDE", " TRUE ")
    mock_secops_instance = MagicMock()
    with patch.object(
        server_mod, "SecOpsClient", return_value=mock_secops_instance
    ):
        server_mod.get_chronicle_client(**override_kwargs)

    mock_secops_instance.chronicle.assert_called_once_with(**expected_kwargs)


def test_get_chronicle_client_supports_parameter_only_mode_without_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Callers can supply project_id, customer_id, and region directly when env vars are unset."""
    monkeypatch.delenv("CHRONICLE_PROJECT_ID", raising=False)
    monkeypatch.delenv("CHRONICLE_CUSTOMER_ID", raising=False)
    monkeypatch.delenv("CHRONICLE_REGION", raising=False)
    monkeypatch.delenv("CHRONICLE_ALLOW_TENANT_OVERRIDE", raising=False)
    monkeypatch.setattr(
        server_mod, "DEFAULT_PROJECT_ID", server_mod._IMPORT_PROJECT_ID
    )
    monkeypatch.setattr(
        server_mod, "DEFAULT_CUSTOMER_ID", server_mod._IMPORT_CUSTOMER_ID
    )
    monkeypatch.setattr(
        server_mod, "DEFAULT_REGION", server_mod._IMPORT_REGION
    )

    mock_secops_instance = MagicMock()
    with patch.object(
        server_mod, "SecOpsClient", return_value=mock_secops_instance
    ):
        server_mod.get_chronicle_client(
            project_id=SECONDARY_PROJECT_ID,
            customer_id=SECONDARY_CUSTOMER_ID,
        )
        server_mod.get_chronicle_client(
            project_id=CONFIGURED_PROJECT_ID,
            customer_id=CONFIGURED_CUSTOMER_ID,
            region=SECONDARY_REGION,
        )

    assert [
        c.kwargs for c in mock_secops_instance.chronicle.call_args_list
    ] == [
        {
            "customer_id": SECONDARY_CUSTOMER_ID,
            "project_id": SECONDARY_PROJECT_ID,
            "region": "us",
        },
        {
            "customer_id": CONFIGURED_CUSTOMER_ID,
            "project_id": CONFIGURED_PROJECT_ID,
            "region": SECONDARY_REGION,
        },
    ]


@pytest.mark.parametrize(
    "regional_lep",
    [
        "us",
        "eu",
        "europe",
        "govcloud-us",
        "asia-southeast1",
        "europe-west2",
        "europe-west12",
        "australia-southeast1",
        "northamerica-northeast2",
        "me-central2",
    ],
)
def test_get_chronicle_client_supports_regional_chronicle_endpoints_when_region_unpinned(
    configured_tenant_env: None,
    monkeypatch: pytest.MonkeyPatch,
    regional_lep: str,
) -> None:
    """When CHRONICLE_REGION is unset, per-call regional endpoints work without override opt-in."""
    monkeypatch.delenv("CHRONICLE_REGION", raising=False)
    monkeypatch.setattr(
        server_mod, "DEFAULT_REGION", server_mod._IMPORT_REGION
    )
    mock_secops_instance = MagicMock()

    with patch.object(
        server_mod, "SecOpsClient", return_value=mock_secops_instance
    ):
        server_mod.get_chronicle_client(region=regional_lep)

    mock_secops_instance.chronicle.assert_called_once_with(
        customer_id=CONFIGURED_CUSTOMER_ID,
        project_id=CONFIGURED_PROJECT_ID,
        region=regional_lep,
    )


def test_missing_tenant_env_and_params_raises_value_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing project_id or customer_id in both params and env raises ValueError."""
    monkeypatch.delenv("CHRONICLE_PROJECT_ID", raising=False)
    monkeypatch.delenv("CHRONICLE_CUSTOMER_ID", raising=False)
    monkeypatch.delenv("CHRONICLE_REGION", raising=False)
    monkeypatch.setattr(
        server_mod, "DEFAULT_PROJECT_ID", server_mod._IMPORT_PROJECT_ID
    )
    monkeypatch.setattr(
        server_mod, "DEFAULT_CUSTOMER_ID", server_mod._IMPORT_CUSTOMER_ID
    )

    with (
        patch.object(server_mod, "SecOpsClient") as mock_cls,
        pytest.raises(ValueError, match="must be provided"),
    ):
        server_mod.get_chronicle_client()

    mock_cls.assert_not_called()


def test_non_string_client_params_raise_value_error(
    configured_tenant_env: None,
) -> None:
    """Non-string client parameters raise ValueError before client initialization."""
    with patch.object(server_mod, "SecOpsClient") as mock_cls:
        with pytest.raises(ValueError, match="Invalid region: expected a string"):
            server_mod.get_chronicle_client(region=123)  # type: ignore[arg-type]
        with pytest.raises(
            ValueError, match="Invalid project_id: expected a string"
        ):
            server_mod.get_chronicle_client(project_id=["proj"])  # type: ignore[arg-type]
        with pytest.raises(
            ValueError, match="Invalid customer_id: expected a string"
        ):
            server_mod.get_chronicle_client(customer_id=456)  # type: ignore[arg-type]

    mock_cls.assert_not_called()


# ---------------------------------------------------------------------------
# 2. Region, project_id, and customer_id format validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "invalid_region",
    [
        "example.com#",
        "example.com/v1#",
        "example.com?x=1",
        "https://example.com",
        "us.example.com",
        "us/../../v1",
        "us@example.com",
        "us:8443",
        "US",
        " us ",
        "us\r\nHeader: 1",
        "us\x00",
        "../us",
        "-",
        "-us",
        "us-",
        "1us",
        "123",
        "dev",
        "staging",
        "a" * 54,
    ],
)
def test_invalid_region_rejected_across_params_and_env(
    configured_tenant_env: None,
    monkeypatch: pytest.MonkeyPatch,
    invalid_region: str,
) -> None:
    """Malformed regions are rejected whether supplied as parameter or env default."""
    client_inits: list[str] = []

    def _forbid_secops_init(*args: Any, **kwargs: Any) -> Any:
        client_inits.append("called")
        raise AssertionError(
            "SecOpsClient must not be initialized on invalid region"
        )

    with patch.object(
        server_mod, "SecOpsClient", side_effect=_forbid_secops_init
    ):
        with pytest.raises(ValueError, match="Invalid Chronicle region format"):
            server_mod.get_chronicle_client(region=invalid_region)

        if "\x00" not in invalid_region:
            monkeypatch.setenv("CHRONICLE_REGION", invalid_region)
            with pytest.raises(
                ValueError, match="Invalid Chronicle region format"
            ):
                server_mod.get_chronicle_client()

    assert client_inits == []


@pytest.mark.parametrize(
    "bad_project_id",
    [
        "../other-project",
        "proj..double-dot",
        "UPPERCASE-PROJ",
        "proj/segment",
        "proj?query=1",
        "proj#section",
        "a",
        "-",
        "-leading-hyphen",
        "trailing-hyphen-",
        "a" * 64,
        "proj with space",
        "proj\nnewline",
    ],
)
def test_invalid_project_id_rejected_across_params_and_env(
    configured_tenant_env: None,
    monkeypatch: pytest.MonkeyPatch,
    bad_project_id: str,
) -> None:
    """Malformed project_id values are rejected under parameter and env config."""
    with patch.object(server_mod, "SecOpsClient") as mock_cls:
        with pytest.raises(ValueError, match="Invalid Google Cloud project_id"):
            server_mod.get_chronicle_client(project_id=bad_project_id)

        monkeypatch.setenv("CHRONICLE_PROJECT_ID", bad_project_id)
        with pytest.raises(ValueError, match="Invalid Google Cloud project_id"):
            server_mod.get_chronicle_client()

    mock_cls.assert_not_called()


@pytest.mark.parametrize(
    "valid_customer_id",
    [
        "a1b2c3d4-e5f6-4321-abcd-ef1234567890",  # UUIDv4 hyphenated
        "A1B2C3D4-E5F6-4321-ABCD-EF1234567890",  # uppercase hyphenated
        "a1b2c3d4e5f64321abcdef1234567890",  # 32-char hex without hyphens
        "550e8400-e29b-11d4-a716-446655440000",  # UUIDv1
        "018f0000-0000-7000-8000-000000000000",  # UUIDv7
    ],
)
def test_valid_32_and_36_char_uuids_accepted_for_customer_id(
    configured_tenant_env: None,
    monkeypatch: pytest.MonkeyPatch,
    valid_customer_id: str,
) -> None:
    """Chronicle customer_id accepts 32-char hex and 36-char hyphenated UUIDs of any version."""
    monkeypatch.setenv("CHRONICLE_CUSTOMER_ID", valid_customer_id)
    mock_secops_instance = MagicMock()
    with patch.object(
        server_mod, "SecOpsClient", return_value=mock_secops_instance
    ):
        server_mod.get_chronicle_client()

    mock_secops_instance.chronicle.assert_called_once_with(
        customer_id=valid_customer_id,
        project_id=CONFIGURED_PROJECT_ID,
        region=CONFIGURED_REGION,
    )


@pytest.mark.parametrize(
    "bad_customer_id",
    [
        "../other-customer",
        "cust/../../rules",
        "cust.dot",
        "cust?query=1",
        "cust#section",
        "cust:colon",
        "cust with space",
        "cust\r\n",
        "cust\x00",
        "-",
        "-1",
        "my-customer",
        "12345",
        "a1b2-c3d4e5f6-4321-abcd-ef1234567890",
        "{a1b2c3d4-e5f6-4321-abcd-ef1234567890}",
        "urn:uuid:a1b2c3d4-e5f6-4321-abcd-ef1234567890",
        "a1b2c3d4e5f64321abcdef1234567890    ",
        "g1b2c3d4-e5f6-4321-abcd-ef1234567890",
    ],
)
def test_invalid_customer_id_rejected_across_params_and_env(
    configured_tenant_env: None,
    monkeypatch: pytest.MonkeyPatch,
    bad_customer_id: str,
) -> None:
    """Malformed customer_id values are rejected under parameter and env config."""
    with patch.object(server_mod, "SecOpsClient") as mock_cls:
        with pytest.raises(ValueError, match="Invalid Chronicle customer_id"):
            server_mod.get_chronicle_client(customer_id=bad_customer_id)

        if "\x00" not in bad_customer_id:
            monkeypatch.setenv("CHRONICLE_CUSTOMER_ID", bad_customer_id)
            with pytest.raises(
                ValueError, match="Invalid Chronicle customer_id"
            ):
                server_mod.get_chronicle_client()

    mock_cls.assert_not_called()


@pytest.mark.asyncio
async def test_search_security_events_enforces_pinning_and_opt_in_and_rejects_malformed_region(
    configured_tenant_env: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tool calls block pinned overrides by default, allow opt-in overrides, and reject bad regions."""
    with patch.object(server_mod, "SecOpsClient") as mock_blocked:
        blocked_result = await security_events.search_security_events(
            text="failed login attempts",
            project_id=SECONDARY_PROJECT_ID,
            customer_id=SECONDARY_CUSTOMER_ID,
            region=SECONDARY_REGION,
        )

    mock_blocked.assert_not_called()
    assert blocked_result["udm_query"] is None
    assert (
        "Overriding configured project_id is not permitted"
        in blocked_result["events"]["error"]
    )

    monkeypatch.setenv("CHRONICLE_ALLOW_TENANT_OVERRIDE", "true")
    mock_secops_instance = MagicMock()
    mock_chronicle = MagicMock()
    mock_chronicle.translate_nl_to_udm.return_value = (
        'metadata.event_type = "USER_LOGIN"'
    )
    mock_chronicle.search_udm.return_value = {"events": [], "total_events": 0}
    mock_secops_instance.chronicle.return_value = mock_chronicle

    with patch.object(
        server_mod, "SecOpsClient", return_value=mock_secops_instance
    ):
        ok_result = await security_events.search_security_events(
            text="failed login attempts",
            project_id=SECONDARY_PROJECT_ID,
            customer_id=SECONDARY_CUSTOMER_ID,
            region=SECONDARY_REGION,
        )

    assert ok_result["udm_query"] == 'metadata.event_type = "USER_LOGIN"'
    mock_secops_instance.chronicle.assert_called_once_with(
        customer_id=SECONDARY_CUSTOMER_ID,
        project_id=SECONDARY_PROJECT_ID,
        region=SECONDARY_REGION,
    )

    with patch.object(server_mod, "SecOpsClient") as mock_cls:
        err_result = await security_events.search_security_events(
            text="failed login attempts",
            region="example.com#",
        )

    mock_cls.assert_not_called()
    assert err_result["udm_query"] is None
    assert "Invalid Chronicle region format" in err_result["events"]["error"]


@pytest.mark.asyncio
async def test_get_stats_enforces_pinning_and_opt_in_and_rejects_malformed_project_id(
    configured_tenant_env: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """get_stats blocks pinned overrides by default, allows opt-in, and rejects malformed project_id."""
    with patch.object(server_mod, "SecOpsClient") as mock_blocked:
        blocked_result = await stats.get_stats(
            query='metadata.event_type = "USER_LOGIN" match: principal.ip outcome: $count = count(metadata.id)',
            customer_id=SECONDARY_CUSTOMER_ID,
        )

    mock_blocked.assert_not_called()
    assert (
        "Overriding configured customer_id is not permitted"
        in blocked_result["error"]
    )

    monkeypatch.setenv("CHRONICLE_ALLOW_TENANT_OVERRIDE", "true")
    mock_secops_instance = MagicMock()
    mock_chronicle = MagicMock()
    mock_chronicle.get_stats.return_value = {
        "columns": ["principal.ip", "count"],
        "rows": [{"principal.ip": "192.0.2.10", "count": 5}],
        "total_rows": 1,
    }
    mock_secops_instance.chronicle.return_value = mock_chronicle

    with patch.object(
        server_mod, "SecOpsClient", return_value=mock_secops_instance
    ):
        ok_result = await stats.get_stats(
            query='metadata.event_type = "USER_LOGIN" match: principal.ip outcome: $count = count(metadata.id)',
            project_id=SECONDARY_PROJECT_ID,
            customer_id=SECONDARY_CUSTOMER_ID,
            region=SECONDARY_REGION,
        )

    assert ok_result["total_rows"] == 1
    mock_secops_instance.chronicle.assert_called_once_with(
        customer_id=SECONDARY_CUSTOMER_ID,
        project_id=SECONDARY_PROJECT_ID,
        region=SECONDARY_REGION,
    )

    with patch.object(server_mod, "SecOpsClient") as mock_cls:
        err_result = await stats.get_stats(
            query='metadata.event_type = "USER_LOGIN" match: principal.ip outcome: $count = count(metadata.id)',
            project_id="../other-project",
        )

    mock_cls.assert_not_called()
    assert "Invalid Google Cloud project_id" in err_result["error"]


# ---------------------------------------------------------------------------
# 3. Resource identifier validation across tool modules
# ---------------------------------------------------------------------------


INVALID_IDENTIFIERS: list[str] = [
    "../other",
    "..",
    ".",
    "trailing-dot.",
    "-",
    "-1",
    "segment/../../other",
    "id?filter=all",
    "id#section",
    "id%2f..%2fother",
    "id:customAction",
    'id" OR rule = "x',
    "id with spaces",
    "id\r\nnewline",
    "id\x00null",
]


TOOL_PATH_SEGMENT_CASES: list[tuple[str, Any, Callable[[str], Any]]] = [
    (
        "get_curated_rule",
        curated_rules_management,
        lambda bad: curated_rules_management.get_curated_rule(rule_id=bad),
    ),
    (
        "search_curated_detections",
        curated_rules_management,
        lambda bad: curated_rules_management.search_curated_detections(
            rule_id=bad,
            start_time="2025-01-01T00:00:00Z",
            end_time="2025-01-02T00:00:00Z",
        ),
    ),
    (
        "get_curated_rule_set",
        curated_rules_management,
        lambda bad: curated_rules_management.get_curated_rule_set(
            rule_set_id=bad
        ),
    ),
    (
        "update_curated_rule_set_deployment.category_id",
        curated_rules_management,
        lambda bad: curated_rules_management.update_curated_rule_set_deployment(
            category_id=bad,
            rule_set_id="crs_valid_1",
            precision="precise",
            enabled=True,
            alerting=False,
        ),
    ),
    (
        "update_curated_rule_set_deployment.rule_set_id",
        curated_rules_management,
        lambda bad: curated_rules_management.update_curated_rule_set_deployment(
            category_id="cat_valid_1",
            rule_set_id=bad,
            precision="precise",
            enabled=True,
            alerting=False,
        ),
    ),
    (
        "create_data_table",
        data_table_management,
        lambda bad: data_table_management.create_data_table(
            name=bad, description="desc", header={"col1": "STRING"}
        ),
    ),
    (
        "add_rows_to_data_table",
        data_table_management,
        lambda bad: data_table_management.add_rows_to_data_table(
            table_name=bad, rows=[["val1"]]
        ),
    ),
    (
        "list_data_table_rows",
        data_table_management,
        lambda bad: data_table_management.list_data_table_rows(table_name=bad),
    ),
    (
        "delete_data_table_rows.table_name",
        data_table_management,
        lambda bad: data_table_management.delete_data_table_rows(
            table_name=bad, row_ids=["row_1"]
        ),
    ),
    (
        "delete_data_table_rows.row_id",
        data_table_management,
        lambda bad: data_table_management.delete_data_table_rows(
            table_name="valid_table", row_ids=["row_1", bad]
        ),
    ),
    (
        "get_feed",
        feed_management,
        lambda bad: feed_management.get_feed(feed_id=bad),
    ),
    (
        "update_feed",
        feed_management,
        lambda bad: feed_management.update_feed(
            feed_id=bad, display_name="updated"
        ),
    ),
    (
        "enable_feed",
        feed_management,
        lambda bad: feed_management.enable_feed(feed_id=bad),
    ),
    (
        "disable_feed",
        feed_management,
        lambda bad: feed_management.disable_feed(feed_id=bad),
    ),
    (
        "delete_feed",
        feed_management,
        lambda bad: feed_management.delete_feed(feed_id=bad),
    ),
    (
        "generate_feed_secret",
        feed_management,
        lambda bad: feed_management.generate_feed_secret(feed_id=bad),
    ),
    (
        "get_investigation",
        investigation_management,
        lambda bad: investigation_management.get_investigation(
            investigation_id=bad
        ),
    ),
    (
        "trigger_investigation",
        investigation_management,
        lambda bad: investigation_management.trigger_investigation(
            alert_id=bad
        ),
    ),
    (
        "fetch_associated_investigations.alert_ids",
        investigation_management,
        lambda bad: investigation_management.fetch_associated_investigations(
            detection_type="ALERT", alert_ids=["de_valid", bad]
        ),
    ),
    (
        "fetch_associated_investigations.case_ids",
        investigation_management,
        lambda bad: investigation_management.fetch_associated_investigations(
            detection_type="CASE", case_ids=["case_valid", bad]
        ),
    ),
    (
        "ingest_raw_log.log_type",
        log_ingestion,
        lambda bad: log_ingestion.ingest_raw_log(
            log_type=bad, log_message='{"msg": "hi"}'
        ),
    ),
    (
        "ingest_raw_log.forwarder_id",
        log_ingestion,
        lambda bad: log_ingestion.ingest_raw_log(
            log_type="OKTA", log_message='{"msg": "hi"}', forwarder_id=bad
        ),
    ),
    (
        "create_parser",
        parser_management,
        lambda bad: parser_management.create_parser(
            log_type=bad, parser_code="filter {}"
        ),
    ),
    (
        "get_parser.log_type",
        parser_management,
        lambda bad: parser_management.get_parser(
            log_type=bad, parser_id="pa_valid_1"
        ),
    ),
    (
        "get_parser.parser_id",
        parser_management,
        lambda bad: parser_management.get_parser(
            log_type="OKTA", parser_id=bad
        ),
    ),
    (
        "list_parsers",
        parser_management,
        lambda bad: parser_management.list_parsers(log_type=bad),
    ),
    (
        "activate_parser.log_type",
        parser_management,
        lambda bad: parser_management.activate_parser(
            log_type=bad, parser_id="pa_valid_1"
        ),
    ),
    (
        "activate_parser.parser_id",
        parser_management,
        lambda bad: parser_management.activate_parser(
            log_type="OKTA", parser_id=bad
        ),
    ),
    (
        "deactivate_parser.log_type",
        parser_management,
        lambda bad: parser_management.deactivate_parser(
            log_type=bad, parser_id="pa_valid_1"
        ),
    ),
    (
        "deactivate_parser.parser_id",
        parser_management,
        lambda bad: parser_management.deactivate_parser(
            log_type="OKTA", parser_id=bad
        ),
    ),
    (
        "run_parser_against_sample_logs",
        parser_management,
        lambda bad: parser_management.run_parser_against_sample_logs(
            log_type=bad, parser_code="filter {}", sample_logs=["raw"]
        ),
    ),
    (
        "create_reference_list",
        reference_list_management,
        lambda bad: reference_list_management.create_reference_list(
            name=bad, description="desc", entries=["1.2.3.4"]
        ),
    ),
    (
        "get_reference_list",
        reference_list_management,
        lambda bad: reference_list_management.get_reference_list(name=bad),
    ),
    (
        "update_reference_list",
        reference_list_management,
        lambda bad: reference_list_management.update_reference_list(
            name=bad, entries=["1.2.3.4"]
        ),
    ),
    (
        "get_rule_exclusion",
        rule_exclusions,
        lambda bad: rule_exclusions.get_rule_exclusion(exclusion_id=bad),
    ),
    (
        "patch_rule_exclusion",
        rule_exclusions,
        lambda bad: rule_exclusions.patch_rule_exclusion(
            exclusion_id=bad, display_name="updated"
        ),
    ),
    (
        "update_rule_exclusion_deployment",
        rule_exclusions,
        lambda bad: rule_exclusions.update_rule_exclusion_deployment(
            exclusion_id=bad,
            enabled=True,
            archived=False,
            detection_exclusion_application={"rules": []},
        ),
    ),
    (
        "compute_rule_exclusion_activity",
        rule_exclusions,
        lambda bad: rule_exclusions.compute_rule_exclusion_activity(
            exclusion_id=bad,
            start_time=datetime(2025, 1, 1, tzinfo=UTC),
            end_time=datetime(2025, 1, 2, tzinfo=UTC),
        ),
    ),
    (
        "get_security_alert_by_id",
        security_alerts,
        lambda bad: security_alerts.get_security_alert_by_id(alert_id=bad),
    ),
    (
        "do_update_security_alert",
        security_alerts,
        lambda bad: security_alerts.do_update_security_alert(
            alert_id=bad, status="CLOSED"
        ),
    ),
    (
        "get_detection_rule",
        security_rules,
        lambda bad: security_rules.get_detection_rule(rule_id=bad),
    ),
    (
        "get_rule_detections",
        security_rules,
        lambda bad: security_rules.get_rule_detections(rule_id=bad),
    ),
    (
        "list_rule_errors",
        security_rules,
        lambda bad: security_rules.list_rule_errors(rule_id=bad),
    ),
    (
        "update_rule",
        security_rules,
        lambda bad: security_rules.update_rule(
            rule_id=bad, rule_text=SAMPLE_YARA_RULE
        ),
    ),
    (
        "create_retrohunt",
        security_rules,
        lambda bad: security_rules.create_retrohunt(
            rule_id=bad,
            start_time="2025-01-01T00:00:00Z",
            end_time="2025-01-02T00:00:00Z",
        ),
    ),
    (
        "get_retrohunt.rule_id",
        security_rules,
        lambda bad: security_rules.get_retrohunt(
            rule_id=bad, operation_id="oh_valid_1"
        ),
    ),
    (
        "get_retrohunt.operation_id",
        security_rules,
        lambda bad: security_rules.get_retrohunt(
            rule_id="ru_valid_1", operation_id=bad
        ),
    ),
    (
        "create_watchlist",
        watchlist_management,
        lambda bad: watchlist_management.create_watchlist(
            name=bad,
            display_name="High Risk",
            multiplying_factor=2.0,
            description="desc",
        ),
    ),
    (
        "update_watchlist",
        watchlist_management,
        lambda bad: watchlist_management.update_watchlist(
            watchlist_id=bad, display_name="Updated"
        ),
    ),
    (
        "delete_watchlist",
        watchlist_management,
        lambda bad: watchlist_management.delete_watchlist(watchlist_id=bad),
    ),
    (
        "get_watchlist",
        watchlist_management,
        lambda bad: watchlist_management.get_watchlist(watchlist_id=bad),
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_name", "module", "invoker"),
    TOOL_PATH_SEGMENT_CASES,
    ids=[c[0] for c in TOOL_PATH_SEGMENT_CASES],
)
@pytest.mark.parametrize("bad_value", INVALID_IDENTIFIERS)
async def test_all_resource_id_tools_validate_before_client_init(
    case_name: str,
    module: Any,
    invoker: Callable[[str], Any],
    bad_value: str,
) -> None:
    """Every resource-ID tool rejects invalid identifiers before get_chronicle_client."""
    # list_parsers intentionally supports '-' to query across all log types.
    if case_name == "list_parsers" and bad_value == "-":
        return

    with patch.object(module, "get_chronicle_client") as mock_get_client:
        result = await invoker(bad_value)

    mock_get_client.assert_not_called()
    if isinstance(result, dict):
        assert "error" in result
        assert "Invalid " in result["error"]
    else:
        assert isinstance(result, str)
        assert "Invalid " in result


@pytest.mark.asyncio
async def test_log_type_dash_allowed_only_in_list_parsers() -> None:
    """log_type='-' is permitted in list_parsers but rejected in mutation/get tools."""
    mock_chronicle = MagicMock()
    mock_chronicle.list_parsers.return_value = [{"name": "p1"}]

    with patch.object(
        parser_management, "get_chronicle_client", return_value=mock_chronicle
    ):
        listed = await parser_management.list_parsers(log_type="-")
    assert listed == {"parsers": [{"name": "p1"}]}

    with patch.object(
        parser_management, "get_chronicle_client"
    ) as mock_p_client:
        for coro in [
            parser_management.create_parser(
                log_type="-", parser_code="filter {}"
            ),
            parser_management.get_parser(log_type="-", parser_id="pa_1"),
            parser_management.activate_parser(log_type="-", parser_id="pa_1"),
            parser_management.deactivate_parser(log_type="-", parser_id="pa_1"),
            parser_management.run_parser_against_sample_logs(
                log_type="-", parser_code="filter {}", sample_logs=["x"]
            ),
        ]:
            res = await coro
            assert "Invalid log_type format" in res
        mock_p_client.assert_not_called()

    with patch.object(log_ingestion, "get_chronicle_client") as mock_l_client:
        res = await log_ingestion.ingest_raw_log(log_type="-", log_message="x")
        assert "Invalid log_type format" in res
        mock_l_client.assert_not_called()


# ---------------------------------------------------------------------------
# 4. Valid Chronicle rule revision (@v_<sec>_<nsec> and @-) preservation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_valid_rule_revision_ids_preserved_and_invalid_rejected() -> None:
    """ru_<uuid>@v_<sec>_<nsec> works across rule tools while invalid suffixes fail."""
    bare_id = "ru_a1b2c3d4-e5f6-4321-abcd-ef1234567890"
    versioned_id = f"{bare_id}@v_1700000000_123456789"
    dash_rev_id = f"{bare_id}@-"
    canonical_name = (
        f"projects/my-project/locations/us/instances/my-customer/rules/{versioned_id}"
    )

    mock_chronicle = MagicMock()
    mock_chronicle.get_rule.return_value = {"name": canonical_name}
    mock_chronicle.list_detections.return_value = {"detections": []}
    mock_chronicle.list_errors.return_value = {"ruleExecutionErrors": []}
    mock_chronicle.create_retrohunt.return_value = {
        "name": "projects/my-project/locations/us/instances/my-customer/operations/oh_123"
    }
    mock_chronicle.get_retrohunt.return_value = {
        "metadata": {"done": True},
    }
    mock_chronicle.update_rule.return_value = {"name": canonical_name}

    with patch.object(
        security_rules, "get_chronicle_client", return_value=mock_chronicle
    ):
        assert await security_rules.get_detection_rule(versioned_id) == {
            "name": canonical_name
        }
        assert await security_rules.get_rule_detections(versioned_id) == {
            "detections": []
        }
        assert await security_rules.get_rule_detections(dash_rev_id) == {
            "detections": []
        }
        assert await security_rules.list_rule_errors(versioned_id) == {
            "ruleExecutionErrors": []
        }
        assert await security_rules.list_rule_errors(dash_rev_id) == {
            "ruleExecutionErrors": []
        }

        retro = await security_rules.create_retrohunt(
            versioned_id,
            start_time="2025-01-01T00:00:00Z",
            end_time="2025-01-02T00:00:00Z",
        )
        assert retro["status"] == "success"

        retro_status = await security_rules.get_retrohunt(
            versioned_id, operation_id="oh_123"
        )
        assert retro_status["done"] is True

        upd_ver = await security_rules.update_rule(
            versioned_id, SAMPLE_YARA_RULE
        )
        assert bare_id in upd_ver

        upd_short = await security_rules.update_rule(
            f"rules/{versioned_id}", SAMPLE_YARA_RULE
        )
        assert bare_id in upd_short

        upd_canon = await security_rules.update_rule(
            canonical_name, SAMPLE_YARA_RULE
        )
        assert bare_id in upd_canon

    assert [c.args[0] for c in mock_chronicle.update_rule.call_args_list] == [
        bare_id,
        bare_id,
        bare_id,
    ]

    with patch.object(security_rules, "get_chronicle_client") as mock_uncalled:
        res_get_dash = await security_rules.get_detection_rule(dash_rev_id)
        assert "Invalid rule_id format" in res_get_dash["error"]

        res_upd_dash = await security_rules.update_rule(
            dash_rev_id, SAMPLE_YARA_RULE
        )
        assert "Invalid rule_id format" in res_upd_dash

        for bad_rule in [
            f"{bare_id}@example.com",
            f"{bare_id}@v_123/../../other",
            "projects/../other/locations/us/instances/cust/rules/ru_123",
            "projects/my-project/locations/example.com#/instances/cust/rules/ru_123",
            "projects/my-project/locations/us/instances/cust/rules/../../other",
            "projects/my-project/locations/-/instances/cust/rules/ru_123",
            "projects/my-project/locations/us/instances/-/rules/ru_123",
            "projects/my-project/locations/1us/instances/cust/rules/ru_123",
            "projects/my-project/locations/dev/instances/cust/rules/ru_123",
            "projects/my-project/locations/staging/instances/cust/rules/ru_123",
            "projects/my-project/locations/us/instances/cust/rules/ru_123\n",
            "rules/ru_123/extra",
            "rules/ru_123\n",
        ]:
            res_bad = await security_rules.update_rule(
                bad_rule, SAMPLE_YARA_RULE
            )
            assert "Invalid rule_id format" in res_bad

        mock_uncalled.assert_not_called()


@pytest.mark.asyncio
async def test_investigation_tools_normalize_resource_names_and_reject_mismatched_collections() -> None:
    """Investigation tools accept bare, short, and canonical IDs and reject invalid paths."""
    inv_bare = "inv_a1b2c3d4"
    inv_short = f"investigations/{inv_bare}"
    inv_canon = (
        f"projects/my-project/locations/us/instances/my-customer/{inv_short}"
    )
    alert_bare = "de_f47e71ca"
    alert_short = f"alerts/{alert_bare}"
    alert_canon = (
        f"projects/my-project/locations/us/instances/my-customer/{alert_short}"
    )
    case_bare = "12345"
    case_short = f"cases/{case_bare}"
    case_canon = (
        f"projects/my-project/locations/us/instances/my-customer/{case_short}"
    )

    mock_chronicle = MagicMock()
    mock_chronicle.get_investigation.return_value = {"name": inv_canon}
    mock_chronicle.trigger_investigation.return_value = {
        "name": inv_canon,
        "displayName": "Investigation",
        "status": "RUNNING",
        "triggerType": "MANUAL",
        "createTime": "2026-05-28T18:58:18Z",
    }
    mock_chronicle.fetch_associated_investigations.return_value = {
        "associationsList": {}
    }

    with patch.object(
        investigation_management,
        "get_chronicle_client",
        return_value=mock_chronicle,
    ):
        for inv_input in (inv_bare, inv_short, inv_canon):
            res = await investigation_management.get_investigation(inv_input)
            assert res == {"name": inv_canon}

        for alert_input in (alert_bare, alert_short, alert_canon):
            res = await investigation_management.trigger_investigation(
                alert_input
            )
            assert res["alert_id"] == alert_bare

        res_cases = (
            await investigation_management.fetch_associated_investigations(
                detection_type="CASE",
                case_ids=[case_bare, case_short, case_canon],
            )
        )
        assert "error" not in res_cases

        res_alerts = (
            await investigation_management.fetch_associated_investigations(
                detection_type="ALERT",
                alert_ids=[alert_bare, alert_short, alert_canon],
            )
        )
        assert "error" not in res_alerts

    assert [
        c.kwargs["investigation_id"]
        for c in mock_chronicle.get_investigation.call_args_list
    ] == [inv_bare, inv_bare, inv_bare]
    assert [
        c.kwargs["alert_id"]
        for c in mock_chronicle.trigger_investigation.call_args_list
    ] == [alert_bare, alert_bare, alert_bare]
    assert (
        mock_chronicle.fetch_associated_investigations.call_args_list[0].kwargs[
            "case_ids"
        ]
        == [case_bare, case_bare, case_bare]
    )
    assert (
        mock_chronicle.fetch_associated_investigations.call_args_list[1].kwargs[
            "alert_ids"
        ]
        == [alert_bare, alert_bare, alert_bare]
    )

    with patch.object(
        investigation_management, "get_chronicle_client"
    ) as mock_uncalled:
        for bad_inv in [
            "rules/ru_123",
            "projects/my-project/locations/us/instances/my-customer/rules/ru_123",
            "investigations/inv_1/extra",
            "investigations/../other",
            "investigations/inv_1.",
            "investigations/inv_1\n",
            "projects/../other/locations/us/instances/cust/investigations/inv_1",
            "projects/my-project/locations/1us/instances/cust/investigations/inv_1",
            "projects/my-project/locations/dev/instances/cust/investigations/inv_1",
            "projects/my-project/locations/us/instances/cust/investigations/inv_1\n",
        ]:
            res = await investigation_management.get_investigation(bad_inv)
            assert "Invalid investigation_id format" in res["error"]

        for bad_alert in [
            "cases/123",
            "projects/my-project/locations/us/instances/my-customer/cases/123",
            "alerts/de_1/extra",
            "alerts/../other",
        ]:
            res_trig = await investigation_management.trigger_investigation(
                bad_alert
            )
            assert "Invalid alert_id format" in res_trig["error"]
            res_assoc = (
                await investigation_management.fetch_associated_investigations(
                    detection_type="ALERT", alert_ids=[bad_alert]
                )
            )
            assert "Invalid alert_id format" in res_assoc["error"]

        for bad_case in [
            "alerts/de_123",
            "projects/my-project/locations/us/instances/my-customer/alerts/de_123",
            "cases/123/extra",
            "cases/../other",
        ]:
            res_case = (
                await investigation_management.fetch_associated_investigations(
                    detection_type="CASE", case_ids=[bad_case]
                )
            )
            assert "Invalid case_id format" in res_case["error"]

        mock_uncalled.assert_not_called()


@pytest.mark.asyncio
async def test_feed_and_rule_exclusion_tools_normalize_canonical_resource_names() -> None:
    """Feed and rule exclusion tools accept bare, short, and canonical AIP names and reject mismatched collections."""
    feed_bare = "feed-12345"
    feed_short = f"feeds/{feed_bare}"
    feed_canon = (
        f"projects/my-project/locations/us/instances/my-customer/{feed_short}"
    )
    excl_bare = "excl-12345"
    excl_short = f"findingsRefinements/{excl_bare}"
    excl_canon = (
        f"projects/my-project/locations/us/instances/my-customer/{excl_short}"
    )

    mock_chronicle = MagicMock()
    mock_chronicle.get_feed.return_value = {"name": feed_canon}
    mock_chronicle.enable_feed.return_value = {"state": "ACTIVE"}
    mock_chronicle.get_rule_exclusion.return_value = {"name": excl_canon}
    mock_chronicle.patch_rule_exclusion.return_value = {"name": excl_canon}

    with (
        patch.object(
            feed_management,
            "get_chronicle_client",
            return_value=mock_chronicle,
        ),
        patch.object(
            rule_exclusions,
            "get_chronicle_client",
            return_value=mock_chronicle,
        ),
    ):
        for feed_input in (feed_bare, feed_short, feed_canon):
            res = await feed_management.get_feed(feed_input)
            assert res == {"name": feed_canon}
            en = await feed_management.enable_feed(feed_input)
            assert en["id"] == feed_bare

        for excl_input in (excl_bare, excl_short, excl_canon):
            res = await rule_exclusions.get_rule_exclusion(excl_input)
            assert res == {"name": excl_canon}
            patched = await rule_exclusions.patch_rule_exclusion(
                excl_input, display_name="Updated"
            )
            assert patched == {"name": excl_canon}

    assert [
        c.args[0] for c in mock_chronicle.get_feed.call_args_list
    ] == [feed_bare, feed_bare, feed_bare]
    assert [
        c.args[0] for c in mock_chronicle.enable_feed.call_args_list
    ] == [feed_bare, feed_bare, feed_bare]
    assert [
        c.args[0] for c in mock_chronicle.get_rule_exclusion.call_args_list
    ] == [excl_bare, excl_bare, excl_bare]
    assert [
        c.kwargs["exclusion_id"]
        for c in mock_chronicle.patch_rule_exclusion.call_args_list
    ] == [excl_bare, excl_bare, excl_bare]

    with (
        patch.object(feed_management, "get_chronicle_client") as mock_feed_uncalled,
        patch.object(rule_exclusions, "get_chronicle_client") as mock_excl_uncalled,
    ):
        for bad_feed in [
            "rules/ru_123",
            "projects/my-project/locations/us/instances/my-customer/rules/ru_123",
            "feeds/feed_1/extra",
            "feeds/../other",
        ]:
            res = await feed_management.get_feed(bad_feed)
            assert "Invalid feed_id format" in res["error"]

        for bad_excl in [
            "feeds/feed_123",
            "projects/my-project/locations/us/instances/my-customer/feeds/feed_123",
            "findingsRefinements/excl_1/extra",
            "findingsRefinements/../other",
        ]:
            res = await rule_exclusions.get_rule_exclusion(bad_excl)
            assert "Invalid exclusion_id format" in res["error"]

        mock_feed_uncalled.assert_not_called()
        mock_excl_uncalled.assert_not_called()


@pytest.mark.asyncio
async def test_delete_data_table_rows_rejects_string_and_empty_row_ids() -> None:
    """delete_data_table_rows rejects bare strings and empty lists before client initialization."""
    with patch.object(
        data_table_management, "get_chronicle_client"
    ) as mock_uncalled:
        res_empty = await data_table_management.delete_data_table_rows(
            "valid_table", []
        )
        assert "non-empty list" in res_empty

        res_str = await data_table_management.delete_data_table_rows(
            "valid_table", "abc"  # type: ignore[arg-type]
        )
        assert "non-empty list" in res_str

        mock_uncalled.assert_not_called()


# ---------------------------------------------------------------------------
# 5. Transport-level HTTPS host pinning on AuthorizedSession
# ---------------------------------------------------------------------------


class _SyntheticCredentials(Credentials):
    """Minimal static credentials for offline AuthorizedSession tests."""

    def __init__(self) -> None:
        super().__init__()
        self.token = "synthetic-unit-test-token"
        self.expiry = None

    @property
    def valid(self) -> bool:
        return True

    def refresh(self, request: Any) -> None:
        return None


def test_get_chronicle_client_pins_authorized_session_to_region_hosts(
    configured_tenant_env: None,
) -> None:
    """get_chronicle_client pins AuthorizedSession adapters to the validated region's hosts."""
    session = AuthorizedSession(_SyntheticCredentials())
    original_adapter = session.adapters["https://"]
    fake_chronicle = SimpleNamespace(session=session)
    mock_secops_instance = MagicMock()
    mock_secops_instance.chronicle.return_value = fake_chronicle

    with patch.object(
        server_mod, "SecOpsClient", return_value=mock_secops_instance
    ):
        chronicle = server_mod.get_chronicle_client()

    assert chronicle is fake_chronicle
    assert set(session.adapters.keys()) == {
        "https://us-chronicle.googleapis.com/",
        "https://chronicle.us.rep.googleapis.com/",
    }
    assert (
        session.get_adapter(
            "https://us-chronicle.googleapis.com/v1alpha/projects/p/locations/us/instances/c/rules"
        )
        is original_adapter
    )
    assert (
        session.get_adapter(
            "https://chronicle.us.rep.googleapis.com/v1alpha/projects/p/locations/us/instances/c/dataExports"
        )
        is original_adapter
    )
    # Token refresh session remains unpinned so OAuth refresh against oauth2.googleapis.com still works.
    assert "https://" in session._auth_request_session.adapters


@pytest.mark.parametrize(
    "blocked_url",
    [
        "https://example.com/v1alpha/rules",
        "https://example.com#-chronicle.googleapis.com/v1alpha/rules",
        "https://example.com?us-chronicle.googleapis.com/v1alpha/rules",
        "https://example.com\\@us-chronicle.googleapis.com/",
        "https://us-chronicle.googleapis.com.example.com/v1alpha/rules",
        "https://us-chronicle.googleapis.com@example.com/v1alpha/rules",
        "https://us-chronicle.googleapis.com:8443/v1alpha/rules",
        "http://us-chronicle.googleapis.com/v1alpha/rules",
        "https://europe-west2-chronicle.googleapis.com/v1alpha/rules",
        "https://autopush-chronicle.sandbox.googleapis.com/v1alpha/rules",
    ],
)
def test_pinned_authorized_session_blocks_untrusted_hosts_before_socket(
    configured_tenant_env: None,
    blocked_url: str,
) -> None:
    """Unlisted hosts, schemes, ports, and userinfo fail closed with InvalidSchema."""
    session = AuthorizedSession(_SyntheticCredentials())
    adapter = session.adapters["https://"]
    fake_chronicle = SimpleNamespace(session=session)
    mock_secops_instance = MagicMock()
    mock_secops_instance.chronicle.return_value = fake_chronicle

    with patch.object(
        server_mod, "SecOpsClient", return_value=mock_secops_instance
    ):
        server_mod.get_chronicle_client()

    with patch.object(
        adapter,
        "send",
        side_effect=AssertionError("Network send must not run for blocked host"),
    ) as mock_send:
        with pytest.raises(requests.exceptions.InvalidSchema):
            session.get_adapter(blocked_url)
        with pytest.raises(requests.exceptions.InvalidSchema):
            session.get(blocked_url, timeout=1)
        mock_send.assert_not_called()


def test_pinned_authorized_session_blocks_cross_host_http_redirect(
    configured_tenant_env: None,
) -> None:
    """An HTTP 302 redirect from Chronicle to an external host fails closed before the second hop."""
    session = AuthorizedSession(_SyntheticCredentials())
    adapter = session.adapters["https://"]
    fake_chronicle = SimpleNamespace(session=session)
    mock_secops_instance = MagicMock()
    mock_secops_instance.chronicle.return_value = fake_chronicle

    with patch.object(
        server_mod, "SecOpsClient", return_value=mock_secops_instance
    ):
        server_mod.get_chronicle_client()

    redirect_resp = requests.Response()
    redirect_resp.status_code = 302
    redirect_resp.headers["Location"] = "https://example.com/redirected"
    redirect_resp.url = "https://us-chronicle.googleapis.com/v1alpha/rules"
    redirect_resp._content = b""

    def _fake_send(request: requests.PreparedRequest, **kwargs: Any) -> requests.Response:
        redirect_resp.request = request
        return redirect_resp

    with (
        patch.object(adapter, "send", side_effect=_fake_send) as mock_send,
        pytest.raises(requests.exceptions.InvalidSchema),
    ):
        session.get(
            "https://us-chronicle.googleapis.com/v1alpha/rules", timeout=1
        )

    assert mock_send.call_count == 1


def test_pin_chronicle_session_hosts_is_idempotent_with_pre_pinned_sdk_session() -> None:
    """Re-pinning an already-pinned session preserves the existing HTTPAdapter instance."""
    session = AuthorizedSession(_SyntheticCredentials())
    original_adapter = session.adapters["https://"]

    server_mod._pin_chronicle_session_hosts(session, "europe-west2")
    server_mod._pin_chronicle_session_hosts(session, "europe-west2")

    assert set(session.adapters.keys()) == {
        "https://europe-west2-chronicle.googleapis.com/",
        "https://chronicle.europe-west2.rep.googleapis.com/",
    }
    assert (
        session.get_adapter(
            "https://europe-west2-chronicle.googleapis.com/v1alpha/rules"
        )
        is original_adapter
    )


# ---------------------------------------------------------------------------
# 6. Export hygiene
# ---------------------------------------------------------------------------


def test_secops_mcp_tools_wildcard_export_exposes_no_private_helpers() -> None:
    """from secops_mcp.tools import * must not expose private or validator symbols."""
    exported_namespace: dict[str, Any] = {}
    exec("from secops_mcp.tools import *", {}, exported_namespace)  # noqa: S102

    leaked = [
        name
        for name in exported_namespace
        if name.startswith("_")
        or "validate_resource_id" in name
        or "normalize_and_validate_resource_id" in name
        or "validate_log_type" in name
        or "validate_rule_id" in name
        or "normalize_and_validate_rule_id" in name
    ]
    assert leaked == []

    for symbol in getattr(tools_pkg, "__all__", []):
        assert not symbol.startswith("_")

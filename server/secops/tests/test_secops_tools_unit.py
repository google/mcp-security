"Unit tests for time range parameters in search tools."

import sys
import os
import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone, timedelta

# Ensure server/secops is in path to import secops_mcp
current_dir = os.path.dirname(os.path.abspath(__file__))
server_secops_dir = os.path.dirname(current_dir)
if server_secops_dir not in sys.path:
    sys.path.append(server_secops_dir)

# Mock secops if not installed (for unit testing without dependencies)
try:
    import secops
except ImportError:
    mock_secops = MagicMock()
    sys.modules["secops"] = mock_secops
    sys.modules["secops.chronicle"] = MagicMock()
    sys.modules["secops.exceptions"] = MagicMock()

# Mock mcp if not installed
try:
    import mcp
except ImportError:
    mock_mcp = MagicMock()
    sys.modules["mcp"] = mock_mcp
    sys.modules["mcp.server"] = MagicMock()
    sys.modules["mcp.server.fastmcp"] = MagicMock()
    
    # Make @server.tool() a pass-through decorator
    def tool_decorator(*args, **kwargs):
        def wrapper(func):
            return func
        return wrapper
    
    # We need to mock FastMCP class to return an instance that has .tool method
    mock_fastmcp_instance = MagicMock()
    mock_fastmcp_instance.tool.side_effect = tool_decorator
    
    sys.modules["mcp.server.fastmcp"].FastMCP.return_value = mock_fastmcp_instance

from secops_mcp.tools.search import search_udm
from secops_mcp.tools.udm_search import export_udm_search_csv
from secops_mcp.tools.security_events import search_security_events
from secops_mcp.tools.security_rules import get_rule_detections, test_rule as secops_test_rule
from secops_mcp.tools.stats import get_stats

@pytest.fixture
def mock_chronicle_client():
    client = MagicMock()
    # Setup return values for common methods
    client.search_udm.return_value = {"total_events": 0, "events": []}
    client.fetch_udm_search_csv.return_value = {"csv": {"row": []}}
    client.translate_nl_to_udm.return_value = "metadata.event_type = 'USER_LOGIN'"
    client.get_stats.return_value = {
        "columns": ["metadata.event_type", "event_count"],
        "rows": [
            {"metadata.event_type": "USER_LOGIN", "event_count": 150},
            {"metadata.event_type": "NETWORK_CONNECTION", "event_count": 42},
        ],
        "total_rows": 2,
    }
    return client

@pytest.fixture
def mock_get_client(mock_chronicle_client):
    with patch('secops_mcp.tools.search.get_chronicle_client', return_value=mock_chronicle_client) as m1, \
         patch('secops_mcp.tools.udm_search.get_chronicle_client', return_value=mock_chronicle_client) as m2, \
         patch('secops_mcp.tools.security_events.get_chronicle_client', return_value=mock_chronicle_client) as m3, \
         patch('secops_mcp.tools.security_rules.get_chronicle_client', return_value=mock_chronicle_client), \
         patch('secops_mcp.tools.stats.get_chronicle_client', return_value=mock_chronicle_client) as m4:
        yield mock_chronicle_client


@pytest.mark.asyncio
async def test_get_rule_detections_forwards_filters(mock_get_client):
    """Test detection filters use the Chronicle SDK parameter names."""
    expected = {"detections": []}

    def list_detections(
        rule_id,
        start_time=None,
        end_time=None,
        list_basis=None,
        alert_state=None,
        page_size=None,
        page_token=None,
    ):
        if start_time:
            start_time.strftime("%Y-%m-%dT%H:%M:%SZ")
        return expected

    mock_get_client.list_detections.side_effect = list_detections

    result = await get_rule_detections(
        "ru_test",
        alert_state="ALERTING",
        page_size=25,
        page_token="next-page",
    )

    assert result == expected
    call_args = mock_get_client.list_detections.call_args
    assert call_args.args == ("ru_test",)
    assert call_args.kwargs["alert_state"] == "ALERTING"
    assert call_args.kwargs["page_size"] == 25
    assert call_args.kwargs["page_token"] == "next-page"


@pytest.mark.asyncio
async def test_get_rule_detections_forwards_time_range(mock_get_client):
    """Test detection time range parameters are converted and forwarded."""
    await get_rule_detections(
        "ru_test",
        start_time="2025-01-20T00:00:00Z",
        end_time="2025-01-27T23:59:59Z",
        list_basis="DETECTION_TIME",
    )

    call_args = mock_get_client.list_detections.call_args
    assert call_args.kwargs["start_time"] == datetime(
        2025, 1, 20, tzinfo=timezone.utc
    )
    assert call_args.kwargs["end_time"] == datetime(
        2025, 1, 27, 23, 59, 59, tzinfo=timezone.utc
    )
    assert call_args.kwargs["list_basis"] == "DETECTION_TIME"

@pytest.mark.asyncio
async def test_search_udm_with_start_time(mock_get_client):
    """Test search_udm with explicit start_time."""
    start_time_iso = "2023-01-01T10:00:00Z"
    
    await search_udm(
        query="test",
        start_time=start_time_iso,
        project_id="test", 
        customer_id="test"
    )
    
    # Verify search_udm was called with the correct datetime object
    call_args = mock_get_client.search_udm.call_args
    assert call_args is not None
    _, kwargs = call_args
    
    assert "start_time" in kwargs
    assert isinstance(kwargs["start_time"], datetime)
    assert kwargs["start_time"].year == 2023
    assert kwargs["start_time"].month == 1
    assert kwargs["start_time"].day == 1
    assert kwargs["start_time"].hour == 10

@pytest.mark.asyncio
async def test_search_udm_with_start_and_end_time(mock_get_client):
    """Test search_udm with explicit start and end times."""
    start_time_iso = "2023-01-01T10:00:00Z"
    end_time_iso = "2023-01-02T10:00:00Z"
    
    await search_udm(
        query="test",
        start_time=start_time_iso,
        end_time=end_time_iso,
        project_id="test",
        customer_id="test"
    )
    
    call_args = mock_get_client.search_udm.call_args
    _, kwargs = call_args
    
    assert kwargs["start_time"].day == 1
    assert kwargs["end_time"].day == 2

@pytest.mark.asyncio
async def test_export_udm_search_csv_with_times(mock_get_client):
    """Test export_udm_search_csv with explicit times."""
    start_time_iso = "2023-01-01T10:00:00Z"
    
    await export_udm_search_csv(
        query="test",
        fields=["test"],
        start_time=start_time_iso,
        project_id="test",
        customer_id="test"
    )
    
    call_args = mock_get_client.fetch_udm_search_csv.call_args
    _, kwargs = call_args
    
    assert kwargs["start_time"].year == 2023

@pytest.mark.asyncio
async def test_search_security_events_with_times(mock_get_client):
    """Test search_security_events with explicit times."""
    start_time_iso = "2023-01-01T10:00:00Z"
    
    await search_security_events(
        text="test query",
        start_time=start_time_iso,
        project_id="test",
        customer_id="test"
    )
    
    call_args = mock_get_client.search_udm.call_args
    _, kwargs = call_args
    
    assert kwargs["start_time"].year == 2023

@pytest.mark.asyncio
async def test_hours_back_fallback_deterministic(mock_get_client):
    """Test hours_back fallback using time mocking for determinism."""
    hours_back = 48
    fixed_now = datetime(2024, 1, 10, 12, 0, 0, tzinfo=timezone.utc)
    
    # Mock datetime in utils module to freeze time
    with patch('secops_mcp.utils.datetime') as mock_datetime:
        mock_datetime.now.return_value = fixed_now
        # We also need fromisoformat to work if called, but it's not called in fallback path
        # However, parse_time_range imports datetime class, so we are mocking that class.
        # We need to ensure fromisoformat works or isn't called.
        # It IS called if start_time/end_time are strings. Here they are None.
        
        await search_udm(
            query="test",
            hours_back=hours_back,
            project_id="test",
            customer_id="test"
        )
    
    call_args = mock_get_client.search_udm.call_args
    _, kwargs = call_args
    
    expected_end = fixed_now
    expected_start = fixed_now - timedelta(hours=hours_back)
    
    assert kwargs["end_time"] == expected_end
    assert kwargs["start_time"] == expected_start

@pytest.mark.asyncio
async def test_end_time_only_fallback(mock_get_client):
    """Test using end_time without start_time uses hours_back."""
    end_time_iso = "2023-01-02T10:00:00Z"
    hours_back = 24
    
    await search_udm(
        query="test",
        end_time=end_time_iso,
        hours_back=hours_back,
        project_id="test",
        customer_id="test"
    )
    
    call_args = mock_get_client.search_udm.call_args
    _, kwargs = call_args
    
    assert kwargs["end_time"].day == 2
    # Start time should be 24 hours before end time (Jan 1)
    assert kwargs["start_time"].day == 1
    assert kwargs["start_time"].hour == 10

@pytest.mark.asyncio
async def test_invalid_date_format(mock_get_client):
    """Test that invalid date format returns an error structure."""
    invalid_date = "yesterday"
    
    result = await search_udm(
        query="test",
        start_time=invalid_date,
        project_id="test",
        customer_id="test"
    )
    
    assert "error" in result
    assert "Error parsing date format" in result["error"]
    assert "yesterday" in result["error"]

@pytest.mark.asyncio
async def test_start_after_end(mock_get_client):
    """Test that start time after end time returns an error."""
    start_time_iso = "2023-01-02T10:00:00Z"
    end_time_iso = "2023-01-01T10:00:00Z"
    
    result = await search_udm(
        query="test",
        start_time=start_time_iso,
        end_time=end_time_iso,
        project_id="test",
        customer_id="test"
    )
    
    assert "error" in result
    assert "cannot be after end time" in result["error"]

@pytest.mark.asyncio
async def test_export_csv_invalid_date(mock_get_client):
    """Test that export_udm_search_csv returns error string on invalid date."""
    invalid_date = "yesterday"

    result = await export_udm_search_csv(
        query="test",
        fields=["test"],
        start_time=invalid_date,
        project_id="test",
        customer_id="test"
    )

    assert isinstance(result, str)
    assert "Error parsing date format" in result
    assert "yesterday" in result


# =========================================================================
# Tests for test_rule (PR #143)
# =========================================================================

@pytest.mark.asyncio
async def test_test_rule_buffers_end_time_to_start_of_hour(mock_get_client):
    """Test test_rule buffers end_time to start of current hour."""
    mock_get_client.run_rule_test.return_value = [
        {"type": "detection", "detection": {"ruleName": "test_rule", "id": "d-1"}},
        {"type": "progress", "percentDone": 100},
    ]

    result = await secops_test_rule(
        rule_text="rule test { condition: true }",
        project_id="my-proj",
        customer_id="my-cust",
        region="us",
        hours_back=24,
    )

    # Verify run_rule_test was invoked
    mock_get_client.run_rule_test.assert_called_once()
    _, kwargs = mock_get_client.run_rule_test.call_args

    # Check end_time has minute, second, microsecond set to 0 (buffered to start of hour)
    end_time = kwargs["end_time"]
    start_time = kwargs["start_time"]
    assert end_time.minute == 0
    assert end_time.second == 0
    assert end_time.microsecond == 0

    # Check start_time is 24 hours before end_time
    assert end_time - start_time == timedelta(hours=24)

    # Check output contains detection summary
    assert "Total Detections: 1" in result
    assert "Rule successfully detected 1 event(s)" in result


# ---------------------------------------------------------------------------
# Stats tool tests
# ---------------------------------------------------------------------------

# YARA-L 2.0 match:/outcome: queries used across get_stats unit tests.
_STATS_BY_EVENT_TYPE = """\
metadata.event_type != "EVENTTYPE_UNSPECIFIED"
match:
  metadata.event_type
outcome:
  $event_count = count(metadata.id)
"""

_STATS_BY_PRINCIPAL_IP = """\
principal.ip != ""
match:
  principal.ip
outcome:
  $user_count_by_ip = count_distinct(principal.user.userid)
order:
  $user_count_by_ip desc
limit:
  20
"""


@pytest.mark.asyncio
async def test_get_stats_returns_structured_result(mock_get_client):
    """Stats results contain typed columns, rows, and total_rows."""
    result = await get_stats(
        query=_STATS_BY_EVENT_TYPE,
        hours_back=24,
        project_id="test",
        customer_id="test",
    )

    assert "error" not in result, f"Unexpected error: {result.get('error')}"
    assert result["total_rows"] == 2
    # Chronicle :udmSearch strips the leading $ from outcome variable names.
    assert result["columns"] == ["metadata.event_type", "event_count"]
    assert len(result["rows"]) == 2
    # Verify row values are typed correctly (int, not string)
    login_row = next(r for r in result["rows"] if r["metadata.event_type"] == "USER_LOGIN")
    assert login_row["event_count"] == 150


@pytest.mark.asyncio
async def test_get_stats_passes_correct_time_range(mock_get_client):
    """Explicit ISO start/end times are parsed and forwarded as datetime objects."""
    result = await get_stats(
        query=_STATS_BY_EVENT_TYPE,
        start_time="2024-03-01T00:00:00Z",
        end_time="2024-03-02T00:00:00Z",
        project_id="test",
        customer_id="test",
    )

    assert "error" not in result
    call_args = mock_get_client.get_stats.call_args
    _, kwargs = call_args
    assert isinstance(kwargs["start_time"], datetime)
    assert kwargs["start_time"].year == 2024
    assert kwargs["start_time"].month == 3
    assert kwargs["start_time"].day == 1
    assert isinstance(kwargs["end_time"], datetime)
    assert kwargs["end_time"].day == 2
    assert "max_events" not in kwargs
    assert "case_insensitive" not in kwargs


@pytest.mark.asyncio
async def test_get_stats_passes_max_values_param(mock_get_client):
    """max_values is forwarded to the underlying chronicle client."""
    await get_stats(
        query=_STATS_BY_PRINCIPAL_IP,
        max_values=100,
        project_id="test",
        customer_id="test",
    )

    call_kwargs = mock_get_client.get_stats.call_args[1]
    assert call_kwargs["max_values"] == 100


@pytest.mark.asyncio
async def test_get_stats_invalid_date_returns_error(mock_get_client):
    """Invalid ISO date returns error dict — not an exception."""
    result = await get_stats(
        query=_STATS_BY_EVENT_TYPE,
        start_time="not-a-date",
        project_id="test",
        customer_id="test",
    )

    assert "error" in result
    assert "Error parsing date format" in result["error"]
    assert result["columns"] == []
    assert result["rows"] == []
    assert result["total_rows"] == 0
    # Chronicle client must NOT have been called on a bad date
    mock_get_client.get_stats.assert_not_called()


@pytest.mark.asyncio
async def test_get_stats_api_error_returns_error_dict(mock_get_client):
    """A runtime exception from the Chronicle client surfaces as an error dict."""
    mock_get_client.get_stats.side_effect = Exception("Chronicle API unavailable")

    result = await get_stats(
        query=_STATS_BY_EVENT_TYPE,
        project_id="test",
        customer_id="test",
    )

    assert "error" in result
    assert "Chronicle API unavailable" in result["error"]
    assert result["columns"] == []
    assert result["rows"] == []
    assert result["total_rows"] == 0


def _is_server_tool_decorator(decorator: "ast.AST") -> bool:
    """Return True if an AST decorator node is @server.tool or @server.tool(...)."""
    import ast

    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    return (
        isinstance(target, ast.Attribute)
        and target.attr == "tool"
        and isinstance(target.value, ast.Name)
        and target.value.id == "server"
    )


def _audit_secops_tools_exports(
    tools_dir: str, init_path: str, server_path: str
) -> tuple[list[str], dict[str, tuple[str, int]], set[str]]:
    """Audit secops_mcp/tools for wildcard imports, unimported functions, and missing __all__ entries."""
    import ast
    import glob

    errors: list[str] = []

    check_paths = [init_path, server_path] + sorted(
        glob.glob(os.path.join(tools_dir, "*.py"))
    )
    for check_path in dict.fromkeys(check_paths):
        with open(check_path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=check_path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                names = [alias.name for alias in node.names]
                if "*" in names:
                    errors.append(
                        f"{os.path.basename(check_path)}:{node.lineno}: wildcard import 'from {node.module} import *' is not allowed"
                    )

    with open(init_path, encoding="utf-8") as f:
        init_tree = ast.parse(f.read(), filename=init_path)

    imported_by_submodule: dict[str, set[str]] = {}
    all_list: list[str] | None = None
    for node in init_tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
            bucket = imported_by_submodule.setdefault(node.module, set())
            for alias in node.names:
                bucket.add(alias.asname or alias.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    if isinstance(node.value, (ast.List, ast.Tuple)):
                        all_list = [
                            elt.value
                            for elt in node.value.elts
                            if isinstance(elt, ast.Constant)
                            and isinstance(elt.value, str)
                        ]

    if all_list is None:
        errors.append("__init__.py: missing static __all__ list assignment")
        all_set: set[str] = set()
    else:
        all_set = set(all_list)
        if all_list != sorted(all_list):
            errors.append("__init__.py: __all__ must be sorted alphabetically")
        if len(all_list) != len(all_set):
            errors.append("__init__.py: __all__ contains duplicate entries")

    defined_functions: dict[str, tuple[str, int]] = {}
    decorated_tools: set[str] = set()
    for path in sorted(glob.glob(os.path.join(tools_dir, "*.py"))):
        basename = os.path.basename(path)
        if basename == "__init__.py":
            continue
        submodule = os.path.splitext(basename)[0]
        with open(path, encoding="utf-8") as f:
            mod_tree = ast.parse(f.read(), filename=path)
        for node in mod_tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                has_tool_dec = any(
                    _is_server_tool_decorator(d) for d in node.decorator_list
                )
                if has_tool_dec:
                    decorated_tools.add(node.name)
                if not node.name.startswith("_"):
                    defined_functions[node.name] = (basename, node.lineno)
                    if not has_tool_dec:
                        errors.append(
                            f"{basename}:{node.lineno}: public function '{node.name}' is missing @server.tool() decorator (prefix internal helpers with '_')"
                        )
                    if node.name not in imported_by_submodule.get(submodule, set()):
                        errors.append(
                            f"{basename}:{node.lineno}: function '{node.name}' is not imported via 'from .{submodule} import ...' in secops_mcp/tools/__init__.py"
                        )
                    if node.name not in all_set:
                        errors.append(
                            f"{basename}:{node.lineno}: function '{node.name}' is missing from __all__ in secops_mcp/tools/__init__.py"
                        )

    stale_in_all = sorted(all_set - set(defined_functions.keys()))
    if stale_in_all:
        errors.append(
            f"__init__.py: __all__ lists symbols not defined in tools/*.py: {stale_in_all}"
        )

    return errors, defined_functions, decorated_tools


def test_tools_init_explicit_exports_without_splat_imports():
    """Verify secops_mcp.tools.__init__ and server.py have no wildcard imports and export all tools."""
    import secops_mcp.server as server_mod
    import secops_mcp.tools as tools_pkg

    init_path = os.path.abspath(tools_pkg.__file__)
    server_path = os.path.abspath(server_mod.__file__)
    tools_dir = os.path.dirname(init_path)

    errors, defined_functions, decorated_tools = _audit_secops_tools_exports(
        tools_dir, init_path, server_path
    )
    assert not errors, "Tool export audit failed:\n  - " + "\n  - ".join(errors)

    expected_tools = set(defined_functions.keys())
    assert expected_tools == decorated_tools
    assert hasattr(tools_pkg, "__all__")
    assert set(tools_pkg.__all__) == expected_tools
    for name in expected_tools:
        assert callable(getattr(tools_pkg, name))
    assert set(server_mod.server._tool_manager._tools.keys()) == expected_tools
    for leaked_symbol in ("logger", "logging", "datetime", "get_chronicle_client"):
        assert not hasattr(tools_pkg, leaked_symbol)


def test_tools_init_flags_unimported_new_function(tmp_path):
    """Verify _audit_secops_tools_exports flags a newly added function that is not imported in __init__.py."""
    import shutil
    import secops_mcp.server as server_mod
    import secops_mcp.tools as tools_pkg

    src_tools_dir = os.path.dirname(os.path.abspath(tools_pkg.__file__))
    server_path = os.path.abspath(server_mod.__file__)
    tmp_tools_dir = tmp_path / "tools"
    shutil.copytree(src_tools_dir, tmp_tools_dir)

    target_module = tmp_tools_dir / "security_rules.py"
    with open(target_module, "a", encoding="utf-8") as f:
        f.write(
            "\n\n@server.tool()\nasync def unimported_new_secops_tool() -> str:\n    return 'ok'\n"
        )

    errors, _, _ = _audit_secops_tools_exports(
        str(tmp_tools_dir),
        str(tmp_tools_dir / "__init__.py"),
        server_path,
    )
    assert any(
        "security_rules.py:" in err
        and "function 'unimported_new_secops_tool' is not imported via 'from .security_rules import ...'"
        in err
        for err in errors
    ), f"Expected unimported function error, got: {errors}"
    assert any(
        "security_rules.py:" in err
        and "function 'unimported_new_secops_tool' is missing from __all__" in err
        for err in errors
    ), f"Expected missing __all__ error, got: {errors}"


def test_server_main_script_execution_registers_all_tools():
    """Verify running secops_mcp/server.py as __main__ registers all tools on the started server."""
    import runpy
    import secops_mcp.server as server_mod
    import secops_mcp.tools as tools_pkg

    init_path = os.path.abspath(tools_pkg.__file__)
    server_path = os.path.abspath(server_mod.__file__)
    tools_dir = os.path.dirname(init_path)
    _, _, expected_tools = _audit_secops_tools_exports(
        tools_dir, init_path, server_path
    )

    saved_modules = {
        name: mod
        for name, mod in list(sys.modules.items())
        if name == "secops_mcp" or name.startswith("secops_mcp.")
    }
    started_servers = []

    def fake_run(self, *args, **kwargs):
        started_servers.append(self)

    try:
        for name in saved_modules:
            sys.modules.pop(name, None)
        with patch("mcp.server.fastmcp.FastMCP.run", new=fake_run):
            ns = runpy.run_path(server_path, run_name="__main__")
    finally:
        for name in list(sys.modules):
            if name == "secops_mcp" or name.startswith("secops_mcp."):
                sys.modules.pop(name, None)
        sys.modules.update(saved_modules)

    assert len(started_servers) == 1
    assert started_servers[0] is ns["server"]
    assert set(ns["server"]._tool_manager._tools.keys()) == expected_tools

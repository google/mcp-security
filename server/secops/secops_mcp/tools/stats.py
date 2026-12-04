# Copyright 2025 Google LLC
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
"""Security Operations MCP tools for Chronicle stats/aggregation queries."""

import logging
from typing import Any, Dict  # noqa: UP035 - Dict kept for FastMCP tool return annotations

from secops_mcp.server import get_chronicle_client, server
from secops_mcp.utils import parse_time_range

logger = logging.getLogger("secops-mcp")


@server.tool(
    annotations={
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    }
)
async def get_stats(
    query: str,
    hours_back: int = 24,
    start_time: str | None = None,
    end_time: str | None = None,
    max_values: int = 60,
    timeout: int = 120,
    project_id: str | None = None,
    customer_id: str | None = None,
    region: str | None = None,
) -> Dict[str, Any]:  # noqa: UP006 - typing.Dict keeps FastMCP {"result": ...} outputSchema
    """Run a YARA-L 2.0 stats/aggregation query against Chronicle UDM events.

    Executes a Chronicle UDM query using YARA-L 2.0 match and outcome sections,
    returning aggregated results as structured columns and rows. Stats queries are
    significantly faster than full event fetches because they return summary data
    only — ideal for long-tail analysis, frequency counts, top-N rankings, and
    time-bucketed roll-ups.

    Note: Statistical query results are available two hours after ingestion.

    **When to use get_stats vs search_udm:**
    - Use `get_stats` when you need counts, aggregations, or summaries (e.g., top
      source IPs, event frequency by user, distinct process names per host).
    - Use `search_udm` when you need the raw event details themselves.

    **YARA-L 2.0 Query Structure:**
    A stats query is composed of the following sections in order:

    1. **Filtering statement** (required): UDM conditions to filter events.
       Use ``nocase`` in the query text for case-insensitive string matching
       (for example, ``principal.hostname = "host" nocase``).
    2. **match** (optional): Fields to group by, with optional time granularity.
       Syntax: ``match:\\n  field1, field2 [by <N><short_unit> | [by|over every] <time_unit>]``
    3. **outcome** (required): Aggregate expressions assigned to ``$variables``.
       Syntax: ``outcome:\\n  $alias = function(field)``
    4. **order** (optional): Sort direction — ``asc`` (default) or ``desc``.
       Syntax: ``order:\\n  $alias desc``
    5. **limit** (optional): Maximum rows returned.
       Syntax: ``limit:\\n  20``

    **Supported Aggregate Functions:**
    - ``array(field)`` — all values as a list (truncated to 25 random elements)
    - ``array_distinct(field)`` — distinct values as a list (max 25 elements)
    - ``avg(numericField)`` — average, ignoring NULLs
    - ``count(field)`` — number of rows in the group
    - ``count_distinct(field)`` — number of distinct values in the group
    - ``earliest(timestampField)`` — earliest timestamp with microsecond resolution
      (pass a Timestamp proto field such as ``metadata.event_timestamp``, not ``.seconds``)
    - ``latest(timestampField)`` — latest timestamp with microsecond resolution
      (pass a Timestamp proto field such as ``metadata.event_timestamp``, not ``.seconds``)
    - ``max(numericField)`` — maximum value in the group
    - ``min(numericField)`` — minimum value in the group
    - ``stddev(numericField)`` — standard deviation
    - ``sum(numericField)`` — sum, ignoring NULLs

    **Time Granularity (match section):**
    Group by single-unit intervals using ``by`` or ``over every`` with ``minute``/``m``,
    ``hour``/``h``, ``day``/``d``, ``week``/``w``, or ``month``/``mo`` (both keywords
    are functionally equivalent for single units), or use ``by <N><short_unit>``
    (for example, ``by 5m``, ``by 24h``, ``by 14d``) for multi-unit buckets.

    **Example Queries:**
    ```
    # Count of successful user logins grouped by date
    metadata.event_type = "USER_LOGIN"
    $security_result = security_result.action
    $security_result = "ALLOW"
    $date = timestamp.get_date(metadata.event_timestamp.seconds, "America/Los_Angeles")
    match:
        $security_result, $date
    outcome:
        $event_count = count(metadata.id)

    # Top 20 IPs by unique user count (OKTA logs)
    metadata.log_type = "OKTA"
    match:
        principal.ip
    outcome:
        $user_count_by_ip = count_distinct(principal.user.userid)
    order:
        $user_count_by_ip desc
    limit:
        20

    # Event volume per hostname bucketed by day
    $hostname = target.hostname
    match:
        $hostname over every day
    outcome:
        $events_count = count($hostname)

    # Total bytes sent per source IP
    target.ip != ""
    match:
        principal.ip
    outcome:
        $sent_bytes = sum(network.sent_bytes)
    ```

    **Workflow Integration:**
    - Use to triage alerts by frequency before deep-diving into raw events.
    - Identify rare/anomalous values (long-tail) — low-count rows in ``count()``.
    - Scope the blast radius of an incident (how many hosts? how many users?).
    - Feed results into ``search_udm`` with specific field values for full event context.

    Args:
        query (str): YARA-L 2.0 query with a filtering statement and outcome section.
                    The match section is optional; outcome is required for aggregation.
                    Put ``nocase`` in the query text when case-insensitive matching is needed.
        hours_back (int): Hours to look back from now when start_time is not given.
                         Defaults to 24.
        start_time (Optional[str]): Start of time range in ISO 8601 format
                                   (e.g. "2024-01-15T00:00:00Z"). Overrides hours_back.
        end_time (Optional[str]): End of time range in ISO 8601 format. Defaults to now.
        max_values (int): Maximum number of aggregated rows (buckets) to return.
                         Defaults to 60. Increase for high-cardinality group-by fields.
        timeout (int): Request timeout in seconds. Defaults to 120. Increase for
                      complex queries over large time windows.
        project_id (Optional[str]): Google Cloud project ID. Defaults to env config.
        customer_id (Optional[str]): Chronicle customer ID. Defaults to env config.
        region (Optional[str]): Chronicle region (e.g. "us", "europe"). Defaults to env config.

    Returns:
        Dict[str, Any]: A dictionary with:
            - "columns" (List[str]): Ordered list of column names. Chronicle
              ``:udmSearch`` strips the leading ``$`` from ``outcome:`` variable
              names in returned headers (for example, ``user_count_by_ip`` rather
              than ``$user_count_by_ip``).
            - "rows" (List[Dict]): Each row is a dict mapping column name to its value.
              Values are typed: int, float, str, datetime, list, or None.
            - "total_rows" (int): Number of rows returned.
            Returns {"error": str, "columns": [], "rows": [], "total_rows": 0} on failure.

    Example Output:
        {
            "columns": ["principal.ip", "user_count_by_ip"],
            "rows": [
                {"principal.ip": "10.1.2.3", "user_count_by_ip": 412},
                {"principal.ip": "192.168.0.55", "user_count_by_ip": 87}
            ],
            "total_rows": 2
        }

    Next Steps (using MCP-enabled tools):
        - Pivot on high-count rows by passing specific values to ``search_udm`` for
          full event context.
        - Use ``lookup_entity`` on suspicious IPs or hostnames surfaced by stats.
        - Build detection rules targeting aggregation patterns identified here.
        - Export raw matching events with ``export_udm_search_csv`` for top offenders.
    """
    try:
        try:
            start_dt, end_dt = parse_time_range(start_time, end_time, hours_back)
        except ValueError as e:
            logger.error("Error parsing date format: %s", e, exc_info=True)
            return {
                "error": (
                    f"Error parsing date format: {e}. "
                    "Use ISO 8601 format (e.g., 2024-01-15T12:00:00Z)"
                ),
                "columns": [],
                "rows": [],
                "total_rows": 0,
            }

        logger.info(
            "Running stats query - Query: %s, Time Range: %s to %s, max_values: %s",
            query,
            start_dt,
            end_dt,
            max_values,
        )

        chronicle = get_chronicle_client(project_id, customer_id, region)

        results = chronicle.get_stats(
            query=query,
            start_time=start_dt,
            end_time=end_dt,
            max_values=max_values,
            timeout=timeout,
        )

        total_rows = results.get("total_rows", 0)
        logger.info(
            "Stats query returned %s rows across %s columns",
            total_rows,
            len(results.get("columns", [])),
        )

        return results

    except Exception as e:
        logger.error("Error running stats query: %s", e, exc_info=True)
        return {"error": str(e), "columns": [], "rows": [], "total_rows": 0}

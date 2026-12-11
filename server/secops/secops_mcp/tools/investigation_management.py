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
"""Security Operations MCP tools for investigation management."""

import logging
from typing import Any, Dict  # noqa: UP035 - Dict kept for FastMCP tool return annotations

from secops_mcp.server import get_chronicle_client, server
from secops_mcp.utils import _normalize_and_validate_resource_id

logger = logging.getLogger("secops-mcp")


@server.tool(annotations={"readOnlyHint": True})
async def list_investigations(
    page_size: int = 50,
    page_token: str | None = None,
    project_id: str | None = None,
    customer_id: str | None = None,
    region: str | None = None,
) -> Dict[str, Any]:  # noqa: UP006 - typing.Dict keeps FastMCP {"result": ...} outputSchema
    """List all investigations in Chronicle instance.

    Retrieves a paginated list of all investigations with their status,
    verdict, and confidence information. Supports pagination for large
    result sets.

    **Workflow Integration:**
    - Use to get an overview of all active investigations
    - Essential for monitoring investigation status across the environment
    - Can be used to identify investigations that need attention
    - Helps track investigation progress and outcomes

    **Use Cases:**
    - "List all active investigations from the past week"
    - "Show me all investigations with high confidence verdicts"
    - "What investigations are currently in progress?"
    - "Get an overview of recent investigation activity"

    Args:
        page_size (int): Number of investigations to return per page.
            Defaults to 50.
        page_token (Optional[str]): Token for pagination. Use the
            next_page_token from previous response to get next page.
        project_id (Optional[str]): Google Cloud project ID. Defaults to
            environment configuration.
        customer_id (Optional[str]): Chronicle customer ID. Defaults to
            environment configuration.
        region (Optional[str]): Chronicle region (e.g., "us", "europe").
            Defaults to environment configuration.

    Returns:
        Dict[str, Any]: Dictionary containing list of investigations with
            their display names, status, verdict, confidence, and pagination
            token. Returns error message if retrieval fails.

    Next Steps (using MCP-enabled tools):
        - Use `get_investigation` to get detailed info for specific
          investigations
        - Use `fetch_associated_investigations` to find investigations
          linked to alerts or cases
        - For investigations needing action, use alert or case management
          tools
        - Use entity lookup tools on indicators found in investigations
    """
    try:
        chronicle = get_chronicle_client(project_id, customer_id, region)
        logger.info("Listing investigations (page_size=%s)...", page_size)

        result = chronicle.list_investigations(
            page_size=page_size, page_token=page_token
        )

        investigations = result.get("investigations", [])
        logger.info(
            "Successfully retrieved %s investigation(s)", len(investigations)
        )
        return result

    except Exception as e:
        error_msg = f"Error listing investigations: {e}"
        logger.error("Error listing investigations: %s", e, exc_info=True)
        return {"error": error_msg}


@server.tool(annotations={"readOnlyHint": True})
async def get_investigation(
    investigation_id: str,
    project_id: str | None = None,
    customer_id: str | None = None,
    region: str | None = None,
) -> Dict[str, Any]:  # noqa: UP006 - typing.Dict keeps FastMCP {"result": ...} outputSchema
    """Retrieve specific investigation by ID.

    Gets detailed information for a specific investigation including status,
    verdict, confidence, and associated metadata.

    **Workflow Integration:**
    - Use after listing investigations to get detailed information
    - Essential for reviewing investigation findings and recommendations
    - Can be used to check investigation progress and status
    - Helps analysts understand automated analysis results

    **Use Cases:**
    - "Get details for investigation inv_123"
    - "What's the verdict for this investigation?"
    - "Show me the confidence score for this investigation"
    - "Retrieve investigation findings and recommendations"

    Args:
        investigation_id (str): The unique identifier of the investigation
            to retrieve.
        project_id (Optional[str]): Google Cloud project ID. Defaults to
            environment configuration.
        customer_id (Optional[str]): Chronicle customer ID. Defaults to
            environment configuration.
        region (Optional[str]): Chronicle region (e.g., "us", "europe").
            Defaults to environment configuration.

    Returns:
        Dict[str, Any]: Dictionary containing detailed investigation
            information including display name, status, verdict, confidence,
            and timestamps. Returns error message if retrieval fails.

    Next Steps (using MCP-enabled tools):
        - Based on verdict, use alert or case management tools to update
          status
        - Use `fetch_associated_investigations` to find related
          investigations
        - For high-confidence verdicts, consider creating cases or alerts
        - Use entity lookup tools on indicators found in investigation
    """
    try:
        if not investigation_id:
            return {
                "error": (
                    "investigation_id parameter is required and cannot be "
                    "empty"
                )
            }

        clean_investigation_id = _normalize_and_validate_resource_id(
            investigation_id,
            collection="investigations",
            field_name="investigation_id",
        )
        chronicle = get_chronicle_client(project_id, customer_id, region)
        logger.info("Retrieving investigation: %s...", clean_investigation_id)

        investigation = chronicle.get_investigation(
            investigation_id=clean_investigation_id
        )

        if not investigation:
            return {
                "error": f"Investigation not found: {clean_investigation_id}",
                "investigation_id": clean_investigation_id,
            }

        logger.info(
            "Successfully retrieved investigation: %s", clean_investigation_id
        )
        return investigation

    except Exception as e:
        error_msg = f"Error retrieving investigation {investigation_id}: {e}"
        logger.error(
            "Error retrieving investigation %s: %s",
            investigation_id,
            e,
            exc_info=True,
        )
        return {"error": error_msg}


@server.tool(
    annotations={
        "readOnlyHint": False,
        "destructiveHint": False,
    }
)
async def trigger_investigation(
    alert_id: str,
    project_id: str | None = None,
    customer_id: str | None = None,
    region: str | None = None,
) -> Dict[str, Any]:  # noqa: UP006 - typing.Dict keeps FastMCP {"result": ...} outputSchema
    """Create new investigation for a specific alert.

    Triggers automated investigation analysis for a given alert. Returns
    the created investigation details including status and trigger type.

    **Workflow Integration:**
    - Use after identifying high-priority alerts that need investigation
    - Essential for initiating automated analysis and recommendations
    - Can be used as part of incident response workflows
    - Helps automate investigation processes for security alerts

    **Use Cases:**
    - "Trigger an investigation for this high-priority alert"
    - "Create an investigation for alert_123"
    - "Start automated analysis for this suspicious alert"
    - "Initiate investigation for this security event"

    Args:
        alert_id (str): The unique identifier of the alert to investigate.
        project_id (Optional[str]): Google Cloud project ID. Defaults to
            environment configuration.
        customer_id (Optional[str]): Chronicle customer ID. Defaults to
            environment configuration.
        region (Optional[str]): Chronicle region (e.g., "us", "europe").
            Defaults to environment configuration.

    Returns:
        Dict[str, Any]: Dictionary containing created investigation details
            including name, status, and trigger type. Returns error message
            if creation fails.

    Next Steps (using MCP-enabled tools):
        - Use `get_investigation` to check investigation progress and
          results
        - Use `list_investigations` to see all investigations
        - Based on investigation verdict, update alert status using
          `do_update_security_alert`
        - Use entity lookup tools on indicators found in investigation
        - Consider creating a case if investigation confirms threat
    """
    try:
        if not alert_id:
            return {
                "error": "alert_id parameter is required and cannot be empty"
            }

        clean_alert_id = _normalize_and_validate_resource_id(
            alert_id, collection="alerts", field_name="alert_id"
        )
        chronicle = get_chronicle_client(project_id, customer_id, region)
        logger.info("Triggering investigation for alert: %s...", clean_alert_id)

        investigation = chronicle.trigger_investigation(alert_id=clean_alert_id)

        if not investigation:
            return {
                "error": (
                    f"Failed to trigger investigation for alert: {clean_alert_id}"
                ),
                "alert_id": clean_alert_id,
            }

        result = {
            "message": "Successfully triggered investigation",
            "alert_id": clean_alert_id,
            "investigation": {
                "name": investigation.get("name"),
                "display_name": investigation.get("displayName"),
                "status": investigation.get("status"),
                "trigger_type": investigation.get("triggerType"),
                "create_time": investigation.get("createTime"),
            },
        }

        logger.info(
            "Successfully triggered investigation for alert: %s", clean_alert_id
        )
        return result

    except Exception as e:
        error_msg = f"Error triggering investigation for alert {alert_id}: {e}"
        logger.error(
            "Error triggering investigation for alert %s: %s",
            alert_id,
            e,
            exc_info=True,
        )
        return {"error": error_msg}


@server.tool(annotations={"readOnlyHint": True})
async def fetch_associated_investigations(
    detection_type: str,
    alert_ids: list[str] | None = None,
    case_ids: list[str] | None = None,
    association_limit_per_detection: int = 5,
    project_id: str | None = None,
    customer_id: str | None = None,
    region: str | None = None,
) -> Dict[str, Any]:  # noqa: UP006 - typing.Dict keeps FastMCP {"result": ...} outputSchema
    """Retrieve investigations associated with alerts or cases.

    Fetches investigations linked to specific alerts or cases. Supports
    filtering by detection type (ALERT or CASE) and returns investigation
    associations with verdict information.

    **Workflow Integration:**
    - Use to find all investigations related to specific alerts or cases
    - Essential for understanding investigation history and outcomes
    - Can be used to correlate multiple investigations
    - Helps track investigation progress across related detections

    **Use Cases:**
    - "What investigations are associated with this alert?"
    - "Show me all investigations for these cases"
    - "Find investigations related to alert_123 and alert_456"
    - "Get investigation history for this case"

    Args:
        detection_type (str): Type of detection to query. Valid values:
            "ALERT", "CASE", "DETECTION_TYPE_ALERT", "DETECTION_TYPE_CASE".
        alert_ids (Optional[List[str]]): List of alert IDs to query.
            Required if detection_type is ALERT.
        case_ids (Optional[List[str]]): List of case IDs to query.
            Required if detection_type is CASE.
        association_limit_per_detection (int): Maximum number of
            investigations to return per detection. Defaults to 5.
        project_id (Optional[str]): Google Cloud project ID. Defaults to
            environment configuration.
        customer_id (Optional[str]): Chronicle customer ID. Defaults to
            environment configuration.
        region (Optional[str]): Chronicle region (e.g., "us", "europe").
            Defaults to environment configuration.

    Returns:
        Dict[str, Any]: Dictionary containing investigation associations
            grouped by detection ID, with verdict and confidence information.
            Returns error message if retrieval fails.

    Next Steps (using MCP-enabled tools):
        - Use `get_investigation` to get detailed info for specific
          investigations
        - Based on verdicts, use alert or case management tools to update
          status
        - Use `trigger_investigation` to create new investigations if
          needed
        - Use entity lookup tools on indicators found in investigations
    """
    try:
        detection_type_upper = detection_type.upper()
        valid_types = [
            "ALERT",
            "CASE",
            "DETECTION_TYPE_ALERT",
            "DETECTION_TYPE_CASE",
        ]

        if detection_type_upper not in valid_types:
            return {
                "error": (
                    f"Invalid detection_type: {detection_type}. "
                    f'Valid values: {", ".join(valid_types)}'
                )
            }

        is_alert_type = detection_type_upper in [
            "ALERT",
            "DETECTION_TYPE_ALERT",
        ]

        if is_alert_type and not alert_ids:
            return {
                "error": (
                    "alert_ids parameter is required when detection_type "
                    "is ALERT"
                )
            }

        if not is_alert_type and not case_ids:
            return {
                "error": (
                    "case_ids parameter is required when detection_type "
                    "is CASE"
                )
            }

        clean_alert_ids = (
            [
                _normalize_and_validate_resource_id(
                    item, collection="alerts", field_name="alert_id"
                )
                for item in alert_ids
            ]
            if alert_ids
            else None
        )
        clean_case_ids = (
            [
                _normalize_and_validate_resource_id(
                    item, collection="cases", field_name="case_id"
                )
                for item in case_ids
            ]
            if case_ids
            else None
        )

        chronicle = get_chronicle_client(project_id, customer_id, region)

        detection_label = "alert" if is_alert_type else "case"
        ids = clean_alert_ids if is_alert_type else clean_case_ids
        logger.info(
            "Fetching investigations for %s %s(s)...",
            len(ids),
            detection_label,
        )

        result = chronicle.fetch_associated_investigations(
            detection_type=detection_type,
            alert_ids=clean_alert_ids,
            case_ids=clean_case_ids,
            association_limit_per_detection=association_limit_per_detection,
        )

        associations_list = result.get("associationsList", {})

        associations_dict = {}
        total_investigations = 0

        for detection_id, data in associations_list.items():
            investigations = data.get("investigations", [])
            total_investigations += len(investigations)

            inv_list = []
            for inv in investigations:
                inv_dict = {
                    "name": inv.get("name"),
                    "display_name": inv.get("displayName"),
                    "verdict": inv.get("verdict"),
                    "confidence": inv.get("confidence"),
                    "status": inv.get("status"),
                }
                inv_list.append(inv_dict)

            associations_dict[detection_id] = {
                "investigation_count": len(inv_list),
                "investigations": inv_list,
            }

        response = {
            "message": (
                f"Successfully retrieved investigations for "
                f"{len(associations_dict)} {detection_label}(s)"
            ),
            "detection_type": detection_type,
            "total_detections": len(associations_dict),
            "total_investigations": total_investigations,
            "associations": associations_dict,
        }

        logger.info(
            "Successfully retrieved %s investigation(s) for %s %s(s)",
            total_investigations,
            len(associations_dict),
            detection_label,
        )
        return response

    except Exception as e:
        error_msg = f"Error fetching associated investigations: {e}"
        logger.error(
            "Error fetching associated investigations: %s",
            e,
            exc_info=True,
        )
        return {"error": error_msg}

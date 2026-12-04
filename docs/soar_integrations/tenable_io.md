# Tenable IO Integration

This document describes the tools of the Tenable IO integration in the SecOps SOAR MCP Server.
Enable it with `--integrations tenable.io`.

## Available Tools

### tenable_io_get_vulnerability_details
- **Description:** Retrieve vulnerability details from Tenable.io.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `plugin_i_ds` (str, optional): Specify a comma-separated list of plugin IDs for which you want to return details.
    - `create_insight` (bool, optional): If enabled, action will create an insight containing information about all of the processed plugin ids.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### tenable_io_list_policies
- **Description:** List available policies in Tenable.io.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `filter_logic` (list[str], optional): Specify what filter logic should be applied.
    - `filter_value` (str, optional): Specify what value should be used in the filter. If "Equal" is selected, action will try to find the exact match among record types and if "Contains" is selected, action will try to find items that contain that substring. If nothing is provided in this parameter, the filter will not be applied.
    - `max_policies_to_return` (str, optional): Specify how many policies to return. Default: 50. Max: 100.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### tenable_io_list_endpoint_vulnerabilities
- **Description:** List endpoint vulnerabilities in Tenable.io. Supported entities: IP Address, Hostname.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `lowest_severity_to_fetch` (list[str], optional): Specify the lowest severity that will be used to fetch vulnerabilities.
    - `max_vulnerabilities_to_return` (str, optional): Specify how many vulnerabilities to return per entity. Default: 50. Maximum: 200.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### tenable_io_list_scanners
- **Description:** List available scanners in Tenable.io.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `filter_logic` (list[str], optional): Specify what filter logic should be applied.
    - `filter_value` (str, optional): Specify what value should be used in the filter. If "Equal" is selected, action will try to find the exact match among record types and if "Contains" is selected, action will try to find items that contain that substring. If nothing is provided in this parameter, the filter will not be applied.
    - `max_scanners_to_return` (str, optional): Specify how many scanners to return. Default: 50. Max: 100.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### tenable_io_ping
- **Description:** Test connectivity to the Tenable.io with parameters provided at the integration configuration page on the Marketplace tab.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### tenable_io_scan_endpoints
- **Description:** Initiate a scan on endpoints in Tenable.io. Supported entities: IP Address, Hostname. Note: Action is running as async, please adjust script timeout value in Siemplify IDE for action as needed.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `scan_name` (str, required): Specify the name of the scan.
    - `policy_name` (str, required): Specify the name of the policy that needs to be used for scanning.
    - `scanner_name` (str, optional): Specify the name of the scanner that should be used. If nothing is provided, action will use the default scanner from configuration.
    - `send_report_to` (str, optional): Specify a comma-separated list of email addresses that need to receive the scan report.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### tenable_io_list_plugin_families
- **Description:** List available plugin families from Tenable.io.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `filter_logic` (list[str], optional): Specify what filter logic should be applied.
    - `filter_value` (str, optional): Specify what value should be used in the filter. If “Equal“ is selected, action will try to find the exact match among record types and if “Contains“ is selected, action will try to find items that contain that substring. If nothing is provided in this parameter, the filter will not be applied.
    - `max_plugin_families_to_return` (str, optional): Specify how many plugin families to return. Default: 50.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### tenable_io_enrich_entities
- **Description:** Enrich entities using information from Tenable.io. Supported entities: IP Address, Hostname.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `create_insight` (bool, optional): If enabled, action will create an insight containing all of the retrieved information about the entity.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

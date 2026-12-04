# Trend Micro Apex Central Integration

This document describes the tools of the Trend Micro Apex Central integration in the SecOps SOAR MCP Server.
Enable it with `--integrations trendmicroapexcentral`.

## Available Tools

### trend_micro_apex_central_create_file_udso
- **Description:** Create a User-defined suspicious object based on a file in Trend Micro Apex Central.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `file_paths` (str, required): Specify a comma-separated list of file paths that needs to be used to create a UDSO.
    - `action` (list[str], required): Specify what action should be applied to the UDSO.
    - `note` (str, optional): Specify an additional note for the provided UDSO.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### trend_micro_apex_central_isolate_endpoints
- **Description:** Isolate endpoints in Trend Micro Apex Central. Supported entities: IP Address, Hostname, MAC Address. Note: this action can take several minutes to finish, so consider increasing the timeout in the IDE.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### trend_micro_apex_central_create_entity_udso
- **Description:** Create a User-defined suspicious object based on the entities in Trend Micro Apex Central. Supported entities: IP, URL, Hash. Note: only SHA-1 hashes are supported.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `action` (list[str], required): Specify what action should be applied to the UDSO.
    - `note` (str, optional): Specify an additional note for the provided UDSO. Warning: this note can't contain more than 256 characters.
    - `expire_in_days` (str, optional): Specify in how many days the UDSO should expire. If nothing is provided, UDSO will never expire.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### trend_micro_apex_central_ping
- **Description:** Test connectivity to the Trend Micro Apex Central with parameters provided at the integration configuration page on the Marketplace tab.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### trend_micro_apex_central_unisolate_endpoints
- **Description:** Unisolate endpoints in Trend Micro Apex Central. Supported entities: IP Address, Hostname, MAC Address. Note: this action can take several minutes to finish, so consider increasing the timeout in the IDE.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### trend_micro_apex_central_enrich_entities
- **Description:** Enrich entities with information from Trend Micro Apex Central. Supported entities: IP Address, MAC Address, Hostname, URL, Hash. Note: only SHA-1 hashes are supported.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `create_endpoint_insight` (bool, optional): If enabled, action will create an insight consisting of the information regarding the endpoints that were enriched.
    - `create_udso_insight` (bool, optional): If enabled, action will create an insight consising of the information regarding the entities that matched UDSO.
    - `mark_udso_entities` (bool, optional): If enabled, action will mark all of the entities that were seen in the User-Defined Suspicious Objects list as suspicious.
    - `extract_domain` (bool, optional): If enabled, action will extract domain part of the URL entity and use it for enrichment.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

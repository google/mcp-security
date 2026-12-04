# Shodan Integration

This document describes the tools of the Shodan integration in the SecOps SOAR MCP Server.
Enable it with `--integrations shodan`.

## Available Tools

### shodan_search
- **Description:** Search the SHODAN database.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `search_query` (str, required): Search query; identical syntax to the website. e.g. find Apache webservers located in Germany(apache country:'DE', city:'Berlin')
    - `facets` (str, optional): A comma-separated list of properties to get summary information on. Property names can also be in the format of 'property:count'. (i.e. country:100, city:5). More information can be found at https://developer.shodan.io/api
    - `set_minify` (bool, optional): Whether to minify the banner and only return the important data
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### shodan_get_ip_info
- **Description:** Get all available information on an IP
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `return_historical_banners` (bool, optional): True if all historical banners should be returned
    - `set_minify` (bool, optional): True to only return the list of ports and the general host information, no banners.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### shodan_scan_a_network
- **Description:** Scan a network using Shodan
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### shodan_dns_resolve
- **Description:** Look up the IP address for the provided list of hostnames.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### shodan_get_api_info
- **Description:** Returns information about the API plan belonging to the given API key.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### shodan_ping
- **Description:** Test connectivity
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### shodan_dns_reverse
- **Description:** Look up the hostnames that have been defined for the given list of IP addresses
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### shodan_search_for_exploits
- **Description:** Search across a variety of data sources for exploits and use facets to get summary information.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `search_query` (str, required): Search query used to search the database of known exploits.
    - `facets` (str, optional): A comma-separated list of properties to get summary information on. (i.e. port, source, author). More information can be found at https://developer.shodan.io/api
    - `page` (str, optional): The page number to page through results 100 at a time.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

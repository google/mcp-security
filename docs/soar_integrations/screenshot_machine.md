# Screenshot Machine Integration

This document describes the tools of the Screenshot Machine integration in the SecOps SOAR MCP Server.
Enable it with `--integrations screenshotmachine`.

## Available Tools

### screenshot_machine_take_url_screenshot
- **Description:** Take a screenshot of URL. Supported entities: IP, Hostname and URL.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `image_format` (str, optional): Format of the image, e.g: jpg
    - `delay` (str, optional): Using delay parameter, you can manage how long capturing engine should wait before the screenshot is created. This parameter must be an integer. Default value is 2000.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### screenshot_machine_ping
- **Description:** Test Connectivity
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

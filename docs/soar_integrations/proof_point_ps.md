# Proof Point PS Integration

This document describes the tools of the Proof Point PS integration in the SecOps SOAR MCP Server.
Enable it with `--integrations proofpointemailprotection`.

## Available Tools

### proof_point_ps_ping
- **Description:** Test ProofPoint Protection Server connectivity.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

### proof_point_ps_enrich_entities
- **Description:** Enrich entities with ProofPoint Email Protection.
- **Args:**
    - `case_id` (str, required): The ID of the case.
    - `alert_group_identifiers` (list[str], required): Identifiers for the alert groups.
    - `target_entities` (list[TargetEntity], optional): Optional list of specific target entities (Identifier, EntityType) to run the action on.
    - `scope` (str, optional): Defines the scope for the action. Defaults to 'All entities'.
- **Returns:** (dict) A dictionary containing the result of the action execution.

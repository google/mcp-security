# Chronicle Security Operations (SecOps) MCP Server

This server provides tools for interacting with Chronicle Security Operations using the `secops-py` library.

> This MCP server is built on top of the official [Google SecOps SDK for Python](https://github.com/google/secops-wrapper), which provides a comprehensive wrapper for Google Security Operations APIs.

## Configuration

### Prerequisites

1. **Chronicle Security Operations Account** - You need access to a Chronicle instance
2. **Google Cloud Project** - A project with Chronicle API enabled
3. **API Credentials** - Authentication credentials with appropriate permissions

### MCP Server Configuration

Add the following configuration to your MCP client's settings file:

```json
"secops": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/the/repo/server/secops/secops_mcp",
        "run",
        "server.py"
      ],
      "env": {
        "CHRONICLE_PROJECT_ID": "your-gcp-project-id",
        "CHRONICLE_CUSTOMER_ID": "your-chronicle-customer-id",
        "CHRONICLE_REGION": "us"
      }
    }
```

#### `--env-file`

Recommended: use the `--env-file` option in `uv` to move your secrets to an `.env` file for environment variables. You can create this file or use system environment variables as described below.

Your revised config would then be:

```json
      ...
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/the/repo/server/secops/secops_mcp",
        "run",
        "--env-file",
        "/path/to/the/repo/.env",
        "server.py"
      ],
      "env": {},
      ...
```

Example .env file:
```
CHRONICLE_PROJECT_ID=your-gcp-project-id
CHRONICLE_CUSTOMER_ID=your-chronicle-customer-id
CHRONICLE_REGION=us
# Optional: Uncomment to use service account authentication
# SECOPS_SA_PATH=/path/to/service-account-key.json
```

### Environment Variable Setup

Set up these environment variables in your system:

**For macOS/Linux:**
```bash
export CHRONICLE_PROJECT_ID="your-google-cloud-project-id"
export CHRONICLE_CUSTOMER_ID="your-chronicle-customer-id"
export CHRONICLE_REGION="us"
# Optional: Set this to use service account authentication
# export SECOPS_SA_PATH="/path/to/service-account-key.json"
```

**For Windows PowerShell:**
```powershell
$Env:CHRONICLE_PROJECT_ID = "your-google-cloud-project-id"
$Env:CHRONICLE_CUSTOMER_ID = "your-chronicle-customer-id"
$Env:CHRONICLE_REGION = "us"
# Optional: Set this to use service account authentication
# $Env:SECOPS_SA_PATH = "C:\path\to\service-account-key.json"
```

`CHRONICLE_REGION` accepts a multi-region such as `us`, `eu`, or `europe`, or a regional Chronicle endpoint such as `asia-southeast1`, `europe-west2`, or `australia-southeast1`. When unset, it defaults to `us` and allows per-call `region` selection.

When `CHRONICLE_PROJECT_ID`, `CHRONICLE_CUSTOMER_ID`, or `CHRONICLE_REGION` is set in the server environment, that parameter is pinned to the configured value by default. Set `CHRONICLE_ALLOW_TENANT_OVERRIDE=true` if you want configured environment defaults while still allowing per-call tenant or region overrides.

For more detailed instructions on setting up environment variables, refer to the [usage guide](../usage_guide.md#setting-up-environment-variables).

### Authentication

The MCP server supports two authentication methods:

#### 1. Application Default Credentials (ADC) - Default

By default, the server uses Google Cloud Application Default
Credentials. Authenticate using:

```bash
gcloud auth application-default login
```

This method is recommended for local development and interactive use.

#### 2. Service Account Authentication - Optional

For automated environments, CI/CD pipelines, or when ADC is not
available, you can use service account authentication by setting the
`SECOPS_SA_PATH` environment variable:

**For macOS/Linux:**
```bash
export SECOPS_SA_PATH="/path/to/service-account-key.json"
```

**For Windows PowerShell:**
```powershell
$Env:SECOPS_SA_PATH = "C:\path\to\service-account-key.json"
```

The service account must have the appropriate Chronicle permissions
(see Required Permissions section below).

**Note:** If `SECOPS_SA_PATH` is set, it takes precedence over ADC.
The server will automatically detect and use the service account for
all API calls.

### Parameter-Based Tenant Selection

Each tool accepts optional `project_id`, `customer_id`, and `region` parameters. Dynamic per-call tenant selection works when the corresponding `CHRONICLE_PROJECT_ID`, `CHRONICLE_CUSTOMER_ID`, or `CHRONICLE_REGION` environment variable is left unset, or when `CHRONICLE_ALLOW_TENANT_OVERRIDE=true` is explicitly configured on the server:

```
search_security_events(
  text="suspicious PowerShell execution",
  project_id="different-project-id",
  customer_id="different-customer-id",
  region="eu"
)
```

### Required Permissions

The service account or user credentials need the following Chronicle roles:
- `roles/chronicle.viewer` - For read-only operations
- `roles/chronicle.admin` - For administrative operations

## Tools

- **`search_security_events(text, project_id=None, customer_id=None, hours_back=24, max_events=100, region=None)`**
    - **Description:** Searches for security events in Chronicle using natural language. Translates the natural language query (`text`) into a UDM query and executes it.
    - **Parameters:**
        - `text` (required): Natural language description of the events to find.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `hours_back` (optional): How many hours to look back (default: 24).
        - `max_events` (optional): Maximum number of events to return (default: 100).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing the generated `udm_query` and the `events` results.
    - **Return Example:**
      ```json
      {
        "udm_query": "metadata.event_type = \"NETWORK_HTTP\" metadata.product_name = \"Proxy\"",
        "events": [
          {
            "id": "event-id-123",
            "timestamp": "2023-09-15T14:30:45Z",
            "principal": {
              "hostname": "user-workstation",
              "ip": "10.0.0.12"
            },
            "target": {
              "hostname": "suspicious-domain.com",
              "ip": "203.0.113.100"
            },
            "network": {
              "http": {
                "method": "GET",
                "user_agent": "Mozilla/5.0"
              }
            },
            "metadata": {
              "event_type": "NETWORK_HTTP",
              "product_name": "Proxy"
            }
          }
        ]
      }
      ```

- **`get_security_alerts(project_id=None, customer_id=None, hours_back=24, max_alerts=10, status_filter='feedback_summary.status != "CLOSED"', region=None)`**
    - **Description:** Retrieves security alerts from Chronicle, filtered by time range and status.
    - **Parameters:**
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `hours_back` (optional): How many hours to look back (default: 24).
        - `max_alerts` (optional): Maximum number of alerts to return (default: 10).
        - `status_filter` (optional): Query string to filter alerts by status (default: excludes closed alerts).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Formatted string listing the found security alerts.
    - **Return Example:**
      ```
      ALERT ID: a12b3c45
      RULE NAME: Potential Data Exfiltration
      SEVERITY: High
      CREATION TIME: 2023-09-15T12:34:56Z
      STATUS: NEW
      DESCRIPTION: Large outbound data transfer to rare external domain
      AFFECTED ASSETS: ['workstation-1234', '10.0.0.25']

      ALERT ID: d67e8f90
      RULE NAME: Suspicious PowerShell Command
      SEVERITY: Medium
      CREATION TIME: 2023-09-15T10:11:12Z
      STATUS: IN_PROGRESS
      DESCRIPTION: PowerShell execution with encoded command parameter
      AFFECTED ASSETS: ['admin-laptop', '10.0.0.42']
      ```

- **`lookup_entity(entity_value, project_id=None, customer_id=None, hours_back=24, region=None)`**
    - **Description:** Looks up an entity (IP, domain, hash, etc.) in Chronicle.
    - **Parameters:**
        - `entity_value` (required): Value to look up (IP, domain, hash, etc.).
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `hours_back` (optional): How many hours to look back (default: 24).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Formatted string summarizing the entity information and associated alerts.
    - **Return Example:**
      ```
      ENTITY: 203.0.113.100 (IP Address)
      RISK SCORE: 7.5 (High)
      CLASSIFICATION: Known Command & Control Server
      FIRST SEEN: 2023-09-10T08:15:30Z
      LAST SEEN: 2023-09-15T14:22:10Z

      ASSOCIATED ALERTS:
      - Potential C2 Communication (High) - 2023-09-15T14:22:10Z
      - Suspicious Outbound Connection (Medium) - 2023-09-12T09:30:45Z

      RECENT ACTIVITIES:
      - 12 DNS resolution requests from 3 internal hosts
      - 8 blocked connection attempts from 2 internal hosts
      - 2 successful connections from workstation-1234
      ```

- **`list_security_rules(project_id=None, customer_id=None, region=None)`**
    - **Description:** Lists security detection rules from Chronicle.
    - **Parameters:**
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing the raw API response with the list of rules.
    - **Return Example:**
      ```json
      {
        "rules": [
          {
            "ruleId": "ru_123456",
            "ruleName": "Potential Data Exfiltration",
            "versionId": "rv_123456",
            "metadata": {
              "author": "Chronicle Security",
              "description": "Detects large outbound data transfers to rare domains",
              "severity": "HIGH"
            },
            "enabledAt": "2023-05-12T00:00:00Z",
            "type": "RULE_TYPE_RETROHUNT"
          },
          {
            "ruleId": "ru_789012",
            "ruleName": "Suspicious PowerShell Execution",
            "versionId": "rv_789012",
            "metadata": {
              "author": "Internal SOC",
              "description": "Detects PowerShell execution with encoding or obfuscation",
              "severity": "MEDIUM"
            },
            "enabledAt": "2023-07-25T00:00:00Z",
            "type": "RULE_TYPE_REAL_TIME"
          }
        ]
      }
      ```

- **`update_rule(rule_id, rule_text, project_id=None, customer_id=None, region=None)`**
    - **Description:** Updates an existing YARA-L 2.0 detection rule in place in Chronicle SIEM, preserving its rule ID, deployment state, and revision history.
    - **Parameters:**
        - `rule_id` (required): Unique ID of the rule to update (e.g., `"ru_<UUID>"`).
        - `rule_text` (required): Complete, updated YARA-L 2.0 rule definition.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Formatted string with the rule ID, updated revision ID, and rule name.

- **`get_ioc_matches(project_id=None, customer_id=None, hours_back=24, max_matches=20, region=None)`**
    - **Description:** Retrieves Indicators of Compromise (IoCs) matches from Chronicle within a specified time range.
    - **Parameters:**
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `hours_back` (optional): How many hours to look back (default: 24).
        - `max_matches` (optional): Maximum number of matches to return (default: 20).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Formatted string listing the found IoC matches.
    - **Return Example:**
      ```
      IOC MATCH:
      INDICATOR: evil-domain.com (Domain)
      CATEGORY: Command & Control
      SOURCE: AlienVault OTX
      SEVERITY: High
      MATCHED EVENT: DNS Query from workstation-1234 at 2023-09-15T11:22:33Z

      IOC MATCH:
      INDICATOR: 4d5e6f7g8h9i0j1k2l3m4n5o6p7q8r9s (File Hash)
      CATEGORY: Malware
      SOURCE: VirusTotal
      SEVERITY: Critical
      MATCHED EVENT: Process execution on server-5678 at 2023-09-15T09:18:27Z
      ```

- **`get_threat_intel(query, project_id=None, customer_id=None, region=None)`**
    - **Description:** Get answers to general security domain questions and specific threat intelligence information using Chronicle's AI capabilities.
    - **Parameters:**
        - `query` (required): The security or threat intelligence question to ask.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Formatted text response with information about the requested threat intelligence topic.
    - **Return Example:**
      ```
      The threat actor APT28 (also known as Fancy Bear, Sofacy, or Strontium) is a
      Russian state-sponsored advanced persistent threat group associated with
      Russia's military intelligence agency, the GRU.

      Key characteristics:
      - Active since approximately 2004
      - Primarily targets government, military, and security organizations
      - Known for spear-phishing campaigns and exploitation of zero-day vulnerabilities
      - Has been linked to major operations including the 2016 DNC hack and Olympics-related attacks

      Common TTPs include:
      - Spear-phishing with malicious attachments
      - Credential harvesting through fake login pages
      - Use of custom malware including X-Tunnel, X-Agent, and Lojax
      - Zero-day exploitation
      ```

- **`create_retrohunt(rule_id, start_time, end_time, project_id=None, customer_id=None, region=None)`**
    - **Description:** Creates a retrohunt operation to run a detection rule against historical data for threat hunting. Retrohunts enable identifying past security incidents that match current detection logic or newly discovered threat patterns.
    - **Parameters:**
        - `rule_id` (required): Unique ID of the rule to run against historical data (e.g., "ru_xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx").
        - `start_time` (required): Start of time range in ISO format (e.g., "2024-01-01T00:00:00Z").
        - `end_time` (required): End of time range in ISO format (e.g., "2024-01-08T00:00:00Z").
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing operation details including operation_id for tracking status.
    - **Return Example:**
      ```json
      {
        "operation_id": "oh_077d5ac9-05f1-4331-b33b-d2ff4b09ee50",
        "operation_name": "projects/.../operations/oh_077d5ac9-05f1-4331-b33b-d2ff4b09ee50",
        "rule_id": "ru_19fa6159-b7be-48c0-b822-8a29f749fa0c",
        "start_time": "2024-01-01T00:00:00Z",
        "end_time": "2024-01-08T00:00:00Z",
        "status": "success",
        "message": "Retrohunt created successfully. Use get_retrohunt to check status.",
        "note": "Retrohunts may take minutes to hours depending on data volume."
      }
      ```

- **`get_retrohunt(rule_id, operation_id, project_id=None, customer_id=None, region=None)`**
    - **Description:** Retrieves the status and results of a retrohunt operation. Use this to monitor progress of long-running threat hunting operations and access historical detection results.
    - **Parameters:**
        - `rule_id` (required): Rule ID used to create the retrohunt (e.g., "ru_xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx").
        - `operation_id` (required): Operation ID returned from create_retrohunt (e.g., "oh_077d5ac9-05f1-4331-b33b-d2ff4b09ee50").
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing operation status, progress, and results if complete.
    - **Return Example:**
      ```json
      {
        "operation_id": "oh_077d5ac9-05f1-4331-b33b-d2ff4b09ee50",
        "rule_id": "ru_19fa6159-b7be-48c0-b822-8a29f749fa0c",
        "done": false,
        "status": {},
        "create_time": "2024-01-15T10:30:00Z",
        "progress_percentage": 45,
        "raw_response": { ... }
      }
      ```

- **`search_rule_alerts(start_time, end_time, max_alerts=10, project_id=None, customer_id=None, region=None)`**
    - **Description:** Searches for alerts generated by detection rules across a specified time range. Returns alerts grouped by rule with event samples and metadata.
    - **Parameters:**
        - `start_time` (required): Start of time range in ISO format (e.g., "2024-01-01T00:00:00Z").
        - `end_time` (required): End of time range in ISO format (e.g., "2024-01-02T00:00:00Z").
        - `max_alerts` (optional): Maximum number of alerts to return (default: 10).
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing rule alerts grouped by rule and a truncation flag.
    - **Return Example:**
      ```json
      {
        "ruleAlerts": [
          {
            "ruleMetadata": {
              "ruleId": "ru_123456",
              "properties": {
                "name": "Suspicious PowerShell Execution",
                "severity": "MEDIUM"
              }
            },
            "alerts": [
              {
                "id": "alert-abc123",
                "detectionTimestamp": "2024-01-01T14:30:00Z",
                "alertingType": "RULE_MATCH",
                "resultEvents": { ... }
              }
            ]
          }
        ],
        "tooManyAlerts": false
      }
      ```

- **`list_curated_rules(project_id=None, customer_id=None, region=None, page_size=100, page_token=None, as_list=False)`**
    - **Description:** List all curated detection rules available in Chronicle. Retrieves pre-built detection rules provided by Google that cover common security threats and attack patterns.
    - **Parameters:**
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
        - `page_size` (optional): Maximum number of rules to return per page (default: 100).
        - `page_token` (optional): Token for retrieving next page of results.
        - `as_list` (optional): If True, automatically paginate and return all rules as a list (default: False).
    - **Returns:** Dictionary containing curated rules and pagination metadata.
    - **Return Example:**
      ```json
      {
        "curatedRules": [
          {
            "name": "projects/.../curatedRules/ur_ttp_lol_Atbroker",
            "displayName": "Atbroker.exe Abuse",
            "description": "Detects abuse of Windows Atbroker.exe",
            "severity": "MEDIUM",
            "type": "MULTI_EVENT"
          }
        ],
        "nextPageToken": "token-for-next-page"
      }
      ```

- **`get_curated_rule(rule_id, project_id=None, customer_id=None, region=None)`**
    - **Description:** Retrieve specific curated rule details by rule ID. Fetches complete definition and metadata for a specific Google-curated detection rule.
    - **Parameters:**
        - `rule_id` (required): Unique identifier of the curated rule.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing complete curated rule information.

- **`get_curated_rule_by_name(display_name, project_id=None, customer_id=None, region=None)`**
    - **Description:** Find curated rule by display name. Searches for a curated rule matching the specified human-readable name.
    - **Parameters:**
        - `display_name` (required): Display name of the curated rule to find.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing curated rule information if found.

- **`search_curated_detections(rule_id, start_time, end_time, project_id=None, customer_id=None, region=None, list_basis=None, alert_state=None, page_size=100, page_token=None)`**
    - **Description:** Search detections generated by a specific curated rule within a time range. Useful for investigating threats detected by Google-curated detection content.
    - **Parameters:**
        - `rule_id` (required): Unique identifier of the curated rule.
        - `start_time` (required): Start of search time range in ISO 8601 format (e.g., "2025-01-20T00:00:00Z").
        - `end_time` (required): End of search time range in ISO 8601 format.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
        - `list_basis` (optional): Basis for listing detections ("DETECTION_TIME" or "CREATED_TIME").
        - `alert_state` (optional): Filter by alert state ("ALERTING" or "NOT_ALERTING").
        - `page_size` (optional): Maximum number of detections to return (default: 100).
        - `page_token` (optional): Token for retrieving next page.
    - **Returns:** Dictionary containing detections and pagination metadata.

- **`list_curated_rule_sets(project_id=None, customer_id=None, region=None, page_size=100, page_token=None, as_list=False)`**
    - **Description:** List all curated rule sets available in Chronicle. Retrieves collections of related curated rules grouped by threat category or data source.
    - **Parameters:**
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
        - `page_size` (optional): Maximum number of rule sets to return (default: 100).
        - `page_token` (optional): Token for retrieving next page.
        - `as_list` (optional): If True, automatically paginate and return all rule sets as a list (default: False).
    - **Returns:** Dictionary containing rule sets and pagination metadata.

- **`get_curated_rule_set(rule_set_id, project_id=None, customer_id=None, region=None)`**
    - **Description:** Retrieve specific curated rule set details by ID. Provides information about rules included in the set and deployment options.
    - **Parameters:**
        - `rule_set_id` (required): Unique identifier of the curated rule set.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing complete rule set information.

- **`list_curated_rule_set_deployments(project_id=None, customer_id=None, region=None, page_size=100, page_token=None, as_list=False)`**
    - **Description:** List deployment status of all curated rule sets. Shows enabled status, precision level (broad/precise), and alerting configuration.
    - **Parameters:**
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
        - `page_size` (optional): Maximum number of deployments to return (default: 100).
        - `page_token` (optional): Token for retrieving next page.
        - `as_list` (optional): If True, automatically paginate and return all deployments as a list (default: False).
    - **Returns:** Dictionary containing deployment configurations with enabled status, precision level, and alerting settings.

- **`update_curated_rule_set_deployment(category_id, rule_set_id, precision, enabled, alerting, project_id=None, customer_id=None, region=None)`**
    - **Description:** Update deployment configuration for a curated rule set. Enables/disables rule sets, configures precision level (broad or precise), and controls alerting settings.
    - **Parameters:**
        - `category_id` (required): Category ID of the rule set.
        - `rule_set_id` (required): Unique identifier of the rule set.
        - `precision` (required): Detection precision level ("broad" or "precise").
        - `enabled` (required): Whether to enable the rule set for detection (boolean).
        - `alerting` (required): Whether to enable alerting for detections (boolean).
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing updated deployment configuration.
    - **Note:** Precision modes:
        - **broad**: More detections, potentially higher false positive rate. Better for comprehensive threat hunting.
        - **precise**: Fewer detections, lower false positive rate. Better for production alerting.

### Rule Exclusions Management

- **`create_rule_exclusion(display_name, refinement_type, query, project_id=None, customer_id=None, region=None)`**
    - **Description:** Create a new rule exclusion in Chronicle SIEM to filter out false positives or exclude specific events from triggering detections. Rule exclusions use UDM query syntax to define which events should be excluded from detection rules.
    - **Parameters:**
        - `display_name` (required): User-friendly name for the exclusion.
        - `refinement_type` (required): Type of exclusion refinement. Use "DETECTION_EXCLUSION" for detection exclusions.
        - `query` (required): UDM query defining which events to exclude (e.g., '(domain = "google.com")' or '(ip = "8.8.8.8")').
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing the created exclusion details including name, display_name, and query.
    - **Return Example:**
      ```json
      {
        "name": "projects/123/locations/us/instances/456/findingsRefinements/excl-abc-123",
        "displayName": "Exclude Google Domain",
        "refinementType": "DETECTION_EXCLUSION",
        "query": "(domain = \"google.com\")",
        "createTime": "2024-01-15T10:30:00Z",
        "updateTime": "2024-01-15T10:30:00Z"
      }
      ```

- **`get_rule_exclusion(exclusion_id, project_id=None, customer_id=None, region=None)`**
    - **Description:** Get detailed information about a specific rule exclusion by its ID, including display name, query, refinement type, and deployment status.
    - **Parameters:**
        - `exclusion_id` (required): Exclusion ID only (e.g., "excl-abc-123"), not the full resource name.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Complete exclusion details including query, refinement_type, and deployment configuration.
    - **Return Example:**
      ```json
      {
        "name": "projects/123/locations/us/instances/456/findingsRefinements/excl-abc-123",
        "displayName": "Exclude Google Domain",
        "refinementType": "DETECTION_EXCLUSION",
        "query": "(domain = \"google.com\")",
        "createTime": "2024-01-15T10:30:00Z",
        "updateTime": "2024-01-15T10:30:00Z"
      }
      ```

- **`list_rule_exclusions(page_size=None, page_token=None, project_id=None, customer_id=None, region=None)`**
    - **Description:** List all rule exclusions configured in Chronicle SIEM with pagination support for reviewing and managing exclusions.
    - **Parameters:**
        - `page_size` (optional): Maximum number of exclusions to return per page.
        - `page_token` (optional): Token for retrieving next page of results.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing exclusion data with pagination metadata.
    - **Return Example:**
      ```json
      {
        "findingsRefinements": [
          {
            "name": "projects/123/.../findingsRefinements/excl-abc-123",
            "displayName": "Exclude Google Domain",
            "refinementType": "DETECTION_EXCLUSION",
            "query": "(domain = \"google.com\")"
          },
          {
            "name": "projects/123/.../findingsRefinements/excl-def-456",
            "displayName": "Exclude Scanner IP",
            "refinementType": "DETECTION_EXCLUSION",
            "query": "(ip = \"192.168.1.100\")"
          }
        ],
        "nextPageToken": "token-for-next-page",
        "total_in_page": 2
      }
      ```

- **`patch_rule_exclusion(exclusion_id, display_name=None, query=None, update_mask=None, project_id=None, customer_id=None, region=None)`**
    - **Description:** Update an existing rule exclusion's properties including display name and query. Supports partial updates via update_mask to modify only specific fields.
    - **Parameters:**
        - `exclusion_id` (required): Unique identifier of the exclusion to update.
        - `display_name` (optional): New display name for the exclusion.
        - `query` (optional): New UDM query defining which events to exclude.
        - `update_mask` (optional): Comma-separated list of fields to update (e.g., "display_name,query").
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing the updated exclusion details.
    - **Return Example:**
      ```json
      {
        "name": "projects/123/locations/us/instances/456/findingsRefinements/excl-abc-123",
        "displayName": "Updated Exclusion Name",
        "refinementType": "DETECTION_EXCLUSION",
        "query": "(domain = \"example.com\")",
        "updateTime": "2024-01-15T14:30:00Z"
      }
      ```

- **`update_rule_exclusion_deployment(exclusion_id, enabled, archived, detection_exclusion_application, project_id=None, customer_id=None, region=None)`**
    - **Description:** Manage deployment settings for a rule exclusion including enable/disable status, archive status, and which rules or rule sets the exclusion should be applied to.
    - **Parameters:**
        - `exclusion_id` (required): Unique identifier of the exclusion.
        - `enabled` (required): Whether the exclusion should be active.
        - `archived` (required): Whether the exclusion should be archived.
        - `detection_exclusion_application` (required): Configuration specifying which rules/rule sets to apply exclusion to. Example: `{"curatedRules": [], "curatedRuleSets": [], "rules": ["rule_123"]}`.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing the updated deployment configuration.
    - **Return Example:**
      ```json
      {
        "enabled": true,
        "archived": false,
        "detectionExclusionApplication": {
          "curatedRules": [],
          "curatedRuleSets": [],
          "rules": ["rule_123", "rule_456"]
        }
      }
      ```

- **`compute_rule_exclusion_activity(exclusion_id, start_time, end_time, project_id=None, customer_id=None, region=None)`**
    - **Description:** Calculate activity statistics for a rule exclusion showing how many events were excluded during the specified time period. Helps measure exclusion effectiveness and impact.
    - **Parameters:**
        - `exclusion_id` (required): Unique identifier of the exclusion.
        - `start_time` (required): Start of time period for activity calculation (timezone-aware datetime object).
        - `end_time` (required): End of time period for activity calculation (timezone-aware datetime object).
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing activity statistics including count of excluded events.
    - **Return Example:**
      ```json
      {
        "count": 1247,
        "timeRange": {
          "startTime": "2024-01-01T00:00:00Z",
          "endTime": "2024-01-07T23:59:59Z"
        }
      }
      ```

### Watchlist Management

- **`create_watchlist(name, display_name, multiplying_factor, description, project_id=None, customer_id=None, region=None)`**
    - **Description:** Creates a new watchlist in Chronicle to track high-risk entities and apply risk score multipliers.
    - **Parameters:**
        - `name` (required): Unique identifier for the watchlist (e.g., "critical_threat_actors").
        - `display_name` (required): Human-readable name shown in the UI.
        - `multiplying_factor` (required): Risk score multiplier (e.g., 2.0 doubles the risk score).
        - `description` (required): Purpose and context of the watchlist.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary with created watchlist details including ID and configuration.
    - **Return Example:**
      ```json
      {
        "name": "projects/123/locations/us/instances/456/watchlists/abc-123-def",
        "displayName": "Critical Threat Actors",
        "description": "High-priority threat actors requiring immediate investigation",
        "multiplyingFactor": 2.0,
        "createTime": "2024-01-15T10:30:00Z",
        "updateTime": "2024-01-15T10:30:00Z"
      }
      ```

- **`update_watchlist(watchlist_id, display_name=None, description=None, multiplying_factor=None, entity_population_mechanism=None, watchlist_user_preferences=None, project_id=None, customer_id=None, region=None)`**
    - **Description:** Updates an existing watchlist's configuration, risk multiplier, or preferences.
    - **Parameters:**
        - `watchlist_id` (required): Watchlist ID only (e.g., "abc-123-def").
        - `display_name` (optional): New display name for the watchlist.
        - `description` (optional): New description for the watchlist.
        - `multiplying_factor` (optional): New risk score multiplier.
        - `entity_population_mechanism` (optional): Entity population configuration.
        - `watchlist_user_preferences` (optional): User preferences like pinning.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary with updated watchlist details.
    - **Return Example:**
      ```json
      {
        "name": "projects/123/locations/us/instances/456/watchlists/abc-123-def",
        "displayName": "Updated Critical Threat Actors",
        "description": "Increased multiplier due to active campaign",
        "multiplyingFactor": 3.0,
        "updateTime": "2024-01-15T14:22:00Z"
      }
      ```

- **`delete_watchlist(watchlist_id, force=False, project_id=None, customer_id=None, region=None)`**
    - **Description:** Permanently deletes a watchlist from Chronicle. Use caution as this operation cannot be undone.
    - **Parameters:**
        - `watchlist_id` (required): Watchlist ID only (e.g., "abc-123-def").
        - `force` (optional): Force deletion even if dependencies exist (default: False).
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary confirming deletion or error details.
    - **Return Example:**
      ```json
      {
        "success": true,
        "watchlist_id": "abc-123-def",
        "message": "Watchlist deleted successfully"
      }
      ```

- **`get_watchlist(watchlist_id, project_id=None, customer_id=None, region=None)`**
    - **Description:** Retrieves detailed information about a specific watchlist including configuration and entity membership.
    - **Parameters:**
        - `watchlist_id` (required): Watchlist ID only (e.g., "abc-123-def").
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary with complete watchlist details.
    - **Return Example:**
      ```json
      {
        "name": "projects/123/locations/us/instances/456/watchlists/abc-123-def",
        "displayName": "Critical Threat Actors",
        "description": "High-priority threat actors",
        "multiplyingFactor": 2.0,
        "createTime": "2024-01-15T10:30:00Z",
        "updateTime": "2024-01-15T14:22:00Z",
        "entityCount": 42
      }
      ```

- **`list_watchlists(page_size=None, page_token=None, as_list=False, project_id=None, customer_id=None, region=None)`**
    - **Description:** Lists all watchlists in Chronicle with pagination support.
    - **Parameters:**
        - `page_size` (optional): Number of results per page for pagination.
        - `page_token` (optional): Token for fetching the next page of results.
        - `as_list` (optional): Return all results as a flat list (default: False).
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary with watchlists array and pagination metadata.
    - **Return Example:**
      ```json
      {
        "watchlists": [
          {
            "name": "projects/123/locations/us/instances/456/watchlists/abc-123",
            "displayName": "Critical Threat Actors",
            "multiplyingFactor": 2.0
          },
          {
            "name": "projects/123/locations/us/instances/456/watchlists/def-456",
            "displayName": "Suspicious Domains",
            "multiplyingFactor": 1.5
          }
        ],
        "total_in_page": 2
      }
      ```

### Investigation Management

- **`list_investigations(page_size=50, page_token=None, project_id=None, customer_id=None, region=None)`**
    - **Description:** List all investigations in Chronicle instance. Returns investigation status, verdict, and confidence. Supports pagination.
    - **Parameters:**
        - `page_size` (optional): Number of investigations to return per page (default: 50).
        - `page_token` (optional): Token for pagination from previous response.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing list of investigations with status, verdict, confidence, and pagination token.

- **`get_investigation(investigation_id, project_id=None, customer_id=None, region=None)`**
    - **Description:** Retrieve specific investigation by ID. Returns detailed investigation information including status and verdict.
    - **Parameters:**
        - `investigation_id` (required): The unique identifier of the investigation to retrieve.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing detailed investigation information including display name, status, verdict, confidence, and timestamps.

- **`trigger_investigation(alert_id, project_id=None, customer_id=None, region=None)`**
    - **Description:** Create new investigation for a specific alert. Returns created investigation details and trigger type.
    - **Parameters:**
        - `alert_id` (required): The unique identifier of the alert to investigate.
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing created investigation details including name, status, and trigger type.

- **`fetch_associated_investigations(detection_type, alert_ids=None, case_ids=None, association_limit_per_detection=5, project_id=None, customer_id=None, region=None)`**
    - **Description:** Retrieve investigations associated with alerts or cases. Supports filtering by detection type (ALERT or CASE). Returns investigation associations with verdict information.
    - **Parameters:**
        - `detection_type` (required): Type of detection to query. Valid values: "ALERT", "CASE", "DETECTION_TYPE_ALERT", "DETECTION_TYPE_CASE".
        - `alert_ids` (optional): List of alert IDs to query. Required if detection_type is ALERT.
        - `case_ids` (optional): List of case IDs to query. Required if detection_type is CASE.
        - `association_limit_per_detection` (optional): Maximum number of investigations to return per detection (default: 5).
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing investigation associations grouped by detection ID, with verdict and confidence information.

### Case Management Tools

- **`list_cases(page_size=50, page_token=None, filter_query=None, order_by=None, project_id=None, customer_id=None, region=None)`**
    - **Description:** List cases in Chronicle Security Operations with optional filtering (e.g. stage, priority, assignee, status, tags).
    - **Parameters:**
        - `page_size` (optional): Maximum number of cases to return (default: 50).
        - `page_token` (optional): Pagination token for subsequent pages.
        - `filter_query` (optional): Filter expression (e.g., `'priority = "HIGH" AND status = "OPEN"'`).
        - `order_by` (optional): Sort order for results (e.g., `'create_time desc'`).
        - `project_id` (optional): Google Cloud project ID.
        - `customer_id` (optional): Chronicle customer ID.
        - `region` (optional): Chronicle region.
    - **Returns:** Dictionary containing list of cases and pagination metadata.

- **`get_case(case_id, project_id=None, customer_id=None, region=None)`**
    - **Description:** Retrieve a single case by ID with complete metadata including priority, stage, assignee, tags, insights, and SLA status.
    - **Parameters:**
        - `case_id` (required): The case ID or full resource name.
    - **Returns:** Complete case resource object.

- **`get_case_full_details(case_id, project_id=None, customer_id=None, region=None)`**
    - **Description:** Perform parallel multi-resource triage by concurrently fetching the case details, all associated alerts, and analyst comments in a single unified payload.
    - **Parameters:**
        - `case_id` (required): The case ID.
    - **Returns:** Dictionary containing `case_details`, `case_alerts`, and `case_comments`.

- **`update_case(case_id, update_fields, update_mask=None, project_id=None, customer_id=None, region=None)`**
    - **Description:** Update case properties and metadata with automatic FieldMask generation.
    - **Parameters:**
        - `case_id` (required): The case ID to update.
        - `update_fields` (required): Dictionary of fields to update (e.g., `{'displayName': 'Updated Case Title'}`).
        - `update_mask` (optional): Comma-separated list of field paths (e.g., `'display_name,priority'`).

- **`change_case_priority(case_id, priority, project_id=None, customer_id=None, region=None)`**
    - **Description:** Update case priority, firing the Chronicle SOAR *Case Priority Changed* automated reaction trigger.
    - **Parameters:**
        - `case_id` (required): The case ID.
        - `priority` (required): New priority level (`'LOW'`, `'MEDIUM'`, `'HIGH'`, `'CRITICAL'`).

- **`change_case_stage(case_id, stage, project_id=None, customer_id=None, region=None)`**
    - **Description:** Update case investigation stage, firing the Chronicle SOAR *Case Stage Changed* reaction trigger.
    - **Parameters:**
        - `case_id` (required): The case ID.
        - `stage` (required): New stage name (e.g., `'Triage'`, `'Investigation'`, `'Containment'`, `'Remediation'`).

- **`assign_case(case_id, assignee, project_id=None, customer_id=None, region=None)`**
    - **Description:** Assign or reassign case ownership, firing the Chronicle SOAR *Case Assignee Changed* reaction trigger.
    - **Parameters:**
        - `case_id` (required): The case ID.
        - `assignee` (required): Email or identifier of the assignee.

- **`set_custom_case_fields(case_id, custom_fields, project_id=None, customer_id=None, region=None)`**
    - **Description:** Set custom case fields, firing the Chronicle SOAR *Custom Case Field Changed* reaction trigger.
    - **Parameters:**
        - `case_id` (required): The case ID.
        - `custom_fields` (required): Key-value dictionary of custom fields.

- **`add_case_tag(case_id, tag, project_id=None, customer_id=None, region=None)`** / **`remove_case_tag(case_id, tag, ...)`**
    - **Description:** Add or remove a categorization tag on a case.

- **`add_case_insight(case_id, insight_text, project_id=None, customer_id=None, region=None)`**
    - **Description:** Record an analytical finding, evidence summary, or key decision into the case evidence journal.

- **`pause_case_sla(case_id, reason=None, ...)`** / **`resume_case_sla(case_id, ...)`**
    - **Description:** Pause or resume the active SLA countdown timer for a case.

- **`close_case(case_id, close_reason=None, root_cause=None, ...)`** / **`reopen_case(case_id, ...)`**
    - **Description:** Transition a case to closed or reopened status with resolution reasoning.

- **`list_case_comments(case_id, page_size=50, page_token=None, ...)`**
    - **Description:** List all analyst notes, automated system comments, and discussion threads attached to a case.

- **`create_case_comment(case_id, comment, ...)`** (Alias: **`post_case_comment`**)
    - **Description:** Post a new analyst comment, triage note, or communication entry to the case wall.

---

### Case Alert Management Tools

- **`list_case_alerts(case_id, page_size=50, page_token=None, filter_query=None, ...)`**
    - **Description:** List all security alerts grouped under a specific case.

- **`get_case_alert(case_id, alert_id, ...)`**
    - **Description:** Retrieve full details for a specific alert within a case.

- **`update_case_alert(case_id, alert_id, update_fields, update_mask=None, ...)`**
    - **Description:** Update alert properties with FieldMask support.

- **`change_alert_priority(case_id, alert_id, priority, ...)`**
    - **Description:** Update alert priority, firing the Chronicle SOAR *Alert Priority Changed* reaction trigger.

- **`set_alert_custom_fields(case_id, alert_id, custom_fields, ...)`**
    - **Description:** Set custom fields on an alert, firing the Chronicle SOAR *Alert Custom Field Changed* reaction trigger.

- **`move_case_alert(source_case_id, alert_id, target_case_id, ...)`**
    - **Description:** Move an alert from one case to another to consolidate or split incident investigations.

- **`add_alert_tag(case_id, alert_id, tag, ...)`** / **`remove_alert_tag(case_id, alert_id, tag, ...)`**
    - **Description:** Add or remove categorization tags on an alert.

- **`list_alert_group_identifiers_by_case(case_id, ...)`**
    - **Description:** List alert group identifiers associated with a case for correlated multi-alert investigations.

- **`list_events_by_alert(case_id, alert_id, page_size=50, ...)`** (Alias: **`list_involved_events`**)
    - **Description:** Query and stream the raw forensic events and security telemetry that triggered a specific alert.

---

### Entity Investigation Tools

- **`get_involved_entity(case_id, alert_id, entity_id, ...)`**
    - **Description:** Retrieve details for a specific entity involved in an alert in SOAR context.

- **`list_involved_entities(case_id, alert_id=None, page_size=50, ...)`**
    - **Description:** List all entities (hosts, users, IPs, domains, hashes) involved in a case or alert.

- **`get_entities_by_alert_group_identifiers(case_id, alert_group_identifiers, ...)`**
    - **Description:** Fetch entities associated with specific alert group IDs.

- **`get_entity_details(identifier, ...)`**
    - **Description:** Retrieve rich enrichment data, threat intelligence score, and asset context for an entity.

- **`search_entity(term=None, entity_types=None, is_suspicious=None, page_size=50, ...)`**
    - **Description:** Search across all known entities in the Chronicle SOAR environment matching specific attributes.

---

### Integration Management & Action Execution Tools

- **`list_integrations(page_size=50, page_token=None, ...)`**
    - **Description:** Discover all third-party and custom integrations configured on the tenant (e.g. VirusTotal, SentinelOne, Slack, Jira).

- **`list_integration_actions(integration_id, page_size=50, ...)`**
    - **Description:** List all executable manual and automated actions supported by an integration (e.g. Enrich IP, Isolate Host).

- **`list_integration_instances(integration_id, page_size=50, ...)`**
    - **Description:** List configured environment instances and instance GUIDs for an integration.

- **`execute_integration_instance_test(integration_id, instance_id, ...)`**
    - **Description:** Execute a live connectivity test ('ping') to verify that SecOps can communicate with the third-party service using configured credentials.

- **`execute_manual_action(case_id, action_name, action_provider="Scripts", properties=None, target_entities=None, ...)`**
    - **Description:** Execute a response action (e.g. enrich IOC, block IP, isolate endpoint) on a case, alert, or target entities.

- **`get_action_result_by_id(action_result_id, ...)`**
    - **Description:** Retrieve the execution status, logs, and structured output of an asynchronous action.

---

### Playbook Lifecycle & Execution Tools

- **`list_playbooks(playbook_types=None, filter_query=None, page_size=50, ...)`**
    - **Description:** List automated playbook workflows configured in Chronicle SOAR (e.g. Regular and Nested playbooks).

- **`get_playbook(playbook_id, ...)`**
    - **Description:** Retrieve workflow definition, trigger conditions, and step graph for a playbook.

- **`list_playbook_instances(playbook_id=None, case_id=None, page_size=50, ...)`**
    - **Description:** List historical playbook execution runs and instance tracking data.

- **`execute_playbook(playbook_id, case_id, alert_id=None, ...)`** (Alias: **`trigger_playbook`**)
    - **Description:** Manually trigger a SOAR playbook workflow on a case or alert.

---

### Connector Event Tools

- **`list_connector_events(connector_id=None, page_size=50, ...)`**
    - **Description:** List raw events ingested via security data connectors.

- **`get_connector_event(connector_event_id, ...)`**
    - **Description:** Retrieve complete raw payload and processing status for a connector event.

---

### Case Management

- **`list_case_close_definitions(page_size=50, page_token=None, filter=None, order_by=None, project_id=None, customer_id=None, region=None)`**
    - **Description:** Retrieves configured case close definitions which pair root causes with valid close reasons (e.g., `MALICIOUS`, `NOT_MALICIOUS`, `MAINTENANCE`, `INCONCLUSIVE`). Essential for discovering valid root causes and reasons required to close a case or alert.
    - **Parameters:**
        - `page_size` (optional): Number of definitions to return per page (default: 50).
        - `page_token` (optional): Token for pagination from previous response.
        - `filter` (optional): CEL or standard filter expression to restrict definitions (e.g., `close_reason='MALICIOUS'`).
        - `order_by` (optional): Field expression to order results (e.g., `root_cause desc`).
        - `project_id` (optional): Google Cloud project ID (defaults to environment config).
        - `customer_id` (optional): Chronicle customer ID (defaults to environment config).
        - `region` (optional): Chronicle region (defaults to environment config or 'us').
    - **Returns:** Dictionary containing list of `caseCloseDefinitions` and pagination tokens, or an `error` message upon failure.
    - **Return Example:**
      ```json
      {
        "caseCloseDefinitions": [
          {
            "name": "projects/123/locations/us/instances/456/caseCloseDefinitions/def-1",
            "closeReason": "MALICIOUS",
            "rootCause": "Phishing credential harvest"
          },
          {
            "name": "projects/123/locations/us/instances/456/caseCloseDefinitions/def-2",
            "closeReason": "NOT_MALICIOUS",
            "rootCause": "Authorized Security Test"
          }
        ],
        "nextPageToken": "",
        "totalSize": 2
      }
      ```

## Usage Examples

### Example 1: Natural Language Security Event Search

```
User: Can you find security events related to PowerShell running encoded commands in the last 48 hours?

AI uses: search_security_events(
  text="PowerShell encoded commands",
  hours_back=48
)

AI: I found 5 instances of PowerShell with encoded commands:

1. 2023-09-15T09:12:34Z - User admin-john on workstation-1234
   Command: powershell.exe -EncodedCommand ZQBjAGgAbwAgACIASABlAGwAbABvACIAIAA=

2. 2023-09-14T15:30:22Z - System account on server-db01
   Command: powershell.exe -enc <base64 data>
   [Detected by rule: "Suspicious PowerShell Activity"]
```

### Example 2: Entity Investigation Workflow

```
User: We've identified a suspicious IP 203.0.113.100 in our logs. Can you tell me what we know about it?

AI uses: lookup_entity("203.0.113.100")

AI: The IP 203.0.113.100 is a high-risk (score 7.5) entity classified as a known C2 server.
It was first seen in your environment 5 days ago and last seen today.

It's associated with 2 alerts:
- "Potential C2 Communication" (High severity)
- "Suspicious Outbound Connection" (Medium severity)

Recent activity shows 12 DNS requests from 3 hosts, with 2 successful connections
from workstation-1234.

User: Can you find all the events related to this IP?

AI uses: search_security_events(
  text="communications with IP 203.0.113.100",
  hours_back=72
)

AI: [Displays detailed event information about all communications with this IP]
```

### Example 3: Alert Management

```
User: What security alerts have we received in the last 24 hours?

AI uses: get_security_alerts(hours_back=24)

AI: I found 3 open alerts from the last 24 hours:

1. Potential Data Exfiltration (High)
   Created: 2023-09-15T12:34:56Z
   Affected assets: workstation-1234, 10.0.0.25

2. Suspicious PowerShell Command (Medium)
   Created: 2023-09-15T10:11:12Z
   Affected assets: admin-laptop, 10.0.0.42

3. Unusual Authentication Pattern (Low)
   Created: 2023-09-15T08:07:06Z
   Affected assets: user-john, 10.0.0.35
```

### Example 4: Threat Intelligence Research

```
User: Can you tell me about the Lazarus Group threat actor?

AI uses: get_threat_intel(query="Provide information about the Lazarus Group threat actor")

AI: The Lazarus Group is a North Korean state-sponsored threat actor, also known as:
- Hidden Cobra
- Guardians of Peace
- APT38
- Zinc

Key characteristics:
- Active since at least 2009
- Primarily motivated by financial gain and intelligence gathering
- Known for high-profile attacks including the 2014 Sony Pictures hack, 2016 Bangladesh Bank heist, and various cryptocurrency exchange attacks
- Responsible for developing and deploying WannaCry ransomware

Their TTPs include:
- Sophisticated social engineering and spear-phishing
- Custom malware frameworks including BLINDINGCAN and CROWDEDFLOUNDER
- Watering hole attacks against specific industry sectors
- Advanced persistent access into compromised networks

The group continues to evolve tactics and primarily targets financial institutions, cryptocurrency exchanges, and organizations in sectors of strategic interest to North Korea.
```

### Example 5: Historical Threat Hunting with Retrohunts

```
User: We just created a new detection rule for a recently discovered attack technique. Can you run it against our data from the past week to see if we missed anything?

AI uses: list_security_rules()

AI: I found your rule "Suspicious Lateral Movement Pattern" with ID ru_19fa6159-b7be-48c0-b822-8a29f749fa0c. Let me run a retrohunt against the past week.

AI uses: create_retrohunt(
  rule_id="ru_19fa6159-b7be-48c0-b822-8a29f749fa0c",
  start_time="2024-01-08T00:00:00Z",
  end_time="2024-01-15T00:00:00Z"
)

AI: I've created retrohunt operation oh_077d5ac9-05f1-4331-b33b-d2ff4b09ee50.
This will scan 7 days of historical data. Let me check the status...

AI uses: get_retrohunt(
  rule_id="ru_19fa6159-b7be-48c0-b822-8a29f749fa0c",
  operation_id="oh_077d5ac9-05f1-4331-b33b-d2ff4b09ee50"
)

AI: The retrohunt is currently 45% complete. I'll continue monitoring it.

[After completion]

AI: The retrohunt has completed! It found 3 historical detections that match your new rule:
- 2024-01-10: Lateral movement from workstation-5678 to server-db01
- 2024-01-12: Unusual authentication pattern on admin-laptop
- 2024-01-14: Suspicious network connections from compromised-host-123

These were incidents we missed before creating this rule. Would you like me to investigate any of these further?
```

### Example 6: Rule Alert Analysis

```
User: Show me all the alerts generated by our detection rules in the past 24 hours.

AI uses: search_rule_alerts(
  start_time="2024-01-14T00:00:00Z",
  end_time="2024-01-15T00:00:00Z",
  max_alerts=50
)

AI: I found alerts from 5 different rules in the past 24 hours:

1. **Suspicious PowerShell Execution** (8 alerts)
   - Most recent: 2024-01-15T08:30:00Z
   - Affected hosts: workstation-1234, admin-laptop, server-web01

2. **Potential Data Exfiltration** (3 alerts)
   - Most recent: 2024-01-15T06:15:00Z
   - Affected hosts: workstation-5678

3. **Unusual Authentication Pattern** (12 alerts)
   - Most recent: 2024-01-15T09:45:00Z
   - Multiple hosts

4. **Malware Execution Detected** (2 alerts - High severity)
   - Most recent: 2024-01-15T07:20:00Z
   - Affected hosts: endpoint-9012

5. **C2 Communication Attempt** (1 alert - Critical)
   - Most recent: 2024-01-15T03:10:00Z
   - Affected hosts: compromised-server-345

The high-severity alerts require immediate attention. Would you like me to investigate the C2 communication attempt first?

### Example 7: Curated Rules Management Workflow

```
User: What pre-built detection rules does Chronicle offer for Azure security monitoring?

AI uses: list_curated_rule_sets(as_list=True)

AI: I found several curated rule sets for Azure security monitoring:

1. "Azure - Network" - Detects network-based threats in Azure environments
2. "Azure - Authentication" - Monitors suspicious authentication patterns
3. "Azure - Storage" - Detects unusual storage access patterns

Would you like to enable any of these?

User: Yes, enable the Azure Network rule set with precise detection mode and alerting turned on.

AI uses: list_curated_rule_sets() to get rule set details
AI extracts category_id and rule_set_id from the rule set information

AI uses: update_curated_rule_set_deployment(
  category_id="110fa43d-7165-2355-1985-a63b7cdf90e8",
  rule_set_id="00ad672e-ebb3-0dd1-2a4d-99bd7c5e5f93",
  precision="precise",
  enabled=True,
  alerting=True
)

AI: Successfully enabled the "Azure - Network" rule set with:
- Precision: Precise (lower false positives, better for production alerting)
- Enabled: Yes
- Alerting: Yes

The rule set is now actively monitoring your Azure network traffic.

User: Can you show me what detections this rule set has generated in the last 7 days?

AI uses: get_curated_rule_set(rule_set_id="00ad672e-ebb3-0dd1-2a4d-99bd7c5e5f93")
AI gets the rule IDs from the rule set

AI uses: search_curated_detections(
  rule_id="ur_azure_network_suspicious_traffic",
  start_time="2025-01-20T00:00:00Z",
  end_time="2025-01-27T23:59:59Z"
)

AI: The Azure Network rule set generated 3 detections in the last 7 days:

1. Suspicious outbound connection from Azure VM to known C2 server
   Detection Time: 2025-01-25T14:23:45Z
   Affected Asset: azure-vm-prod-01

2. Unusual data transfer volume to external Azure Storage
   Detection Time: 2025-01-24T09:15:22Z
   Affected Asset: azure-app-service-02

3. Port scanning activity from Azure container instance
   Detection Time: 2025-01-22T16:48:31Z
   Affected Asset: azure-container-instance-03

Would you like me to investigate any of these detections further?
```

### Example 8: Watchlist Management

```
User: Create a watchlist for critical APT threat actors with a 2.5x risk multiplier.

AI uses: create_watchlist(
  name="apt_threat_actors_2024",
  display_name="APT Threat Actors 2024",
  multiplying_factor=2.5,
  description="High-priority APT groups actively targeting our industry"
)

AI: I've created the "APT Threat Actors 2024" watchlist with a 2.5x risk multiplier.
Watchlist ID: abc-123-def

Any entities added to this watchlist will have their risk scores multiplied by 2.5,
helping prioritize alerts and investigations related to these threat actors.

User: Show me all my watchlists.

AI uses: list_watchlists(as_list=True)

AI: You have 3 watchlists configured:

1. APT Threat Actors 2024 (Risk: 2.5x)
   - Created: 2024-01-15
   - For tracking high-priority APT groups

2. Suspicious Domains (Risk: 1.5x)
   - Created: 2024-01-10
   - Domains flagged by threat intelligence

3. Legacy Monitoring (Risk: 1.2x)
   - Created: 2023-12-01
   - Deprecated systems requiring extra monitoring

User: We have an active campaign. Increase the APT watchlist multiplier to 4.0.

AI uses: update_watchlist(
  watchlist_id="abc-123-def",
  multiplying_factor=4.0,
  description="Increased multiplier due to active campaign against our sector"
)

AI: Updated the APT Threat Actors 2024 watchlist:
- Risk multiplier: 2.5x → 4.0x
- Description updated to note the active campaign

This will significantly elevate the priority of any events involving entities
on this watchlist.

User: The campaign has ended. We can remove the APT watchlist now.

AI uses: delete_watchlist(
  watchlist_id="abc-123-def"
)

AI: Successfully deleted the "APT Threat Actors 2024" watchlist.
Entities previously on this watchlist will now use their base risk scores
without the 4.0x multiplier.
```

### Example 9: Parallel Multi-Resource Case Triage & Trigger Workflow

```
User: Can you pull up case 1042, give me a full breakdown of the incident, and raise its priority if it involves compromised credentials?

AI uses: get_case_full_details(case_id="1042")

AI: Here is the unified triage summary for Case #1042:
- Title: Suspicious Kerberoasting Activity Against Service Account
- Priority: MEDIUM
- Stage: Triage
- Assignee: None (Unassigned)
- Associated Alerts (2):
  1. "Potential Kerberoasting SPN Ticket Request" (High)
  2. "Excessive Kerberos TGS Requests from Workstation" (Medium)
- Involved Entities:
  - User: `svc_backup`
  - Host: `ws-fin-08.corp.internal`
- Recent Comments:
  - "Automated ingest: Correlated 2 detections into single incident."

Because this involves active credential abuse against a privileged service account, I recommend escalating to CRITICAL.

User: Yes, escalate the priority to CRITICAL, assign it to me (secops-lead@company.com), and post a triage note.

AI uses: change_case_priority(case_id="1042", priority="CRITICAL")
AI uses: assign_case(case_id="1042", assignee="secops-lead@company.com")
AI uses: create_case_comment(
  case_id="1042",
  comment="Priority escalated to CRITICAL due to confirmed service account credential exposure. Assigned to secops-lead for containment."
)

AI: Case #1042 updated:
- Priority changed to CRITICAL (Chronicle SOAR Case Priority Changed trigger dispatched).
- Assigned to secops-lead@company.com (Case Assignee Changed trigger dispatched).
- Triage comment recorded in the case wall.
```

### Example 10: Integration Connectivity & Manual Action Execution

```
User: Test our VirusTotal integration to see if it's healthy, then enrich the suspicious IP 198.51.100.44 on Case 1042.

AI uses: list_integration_instances(integration_id="VirusTotalV3")
AI extracts instance ID: "3e9496eb-09cd-4b3c-a4ce-4c788d6663a7"

AI uses: execute_integration_instance_test(
  integration_id="VirusTotalV3",
  instance_id="3e9496eb-09cd-4b3c-a4ce-4c788d6663a7"
)

AI: VirusTotal V3 connectivity test succeeded:
"Successfully connected to the VirusTotal server with the provided connection parameters!"

Now executing the manual enrichment action on Case #1042...

AI uses: execute_manual_action(
  case_id="1042",
  action_name="VirusTotalV3_Enrich IP",
  target_entities=[{"entity": "198.51.100.44", "entityType": "IP Address"}]
)

AI: Manual enrichment action dispatched. VirusTotal reputation and ASN data attached to the case evidence graph.
```

## Additional Resources

- [Chronicle API Documentation](https://cloud.google.com/chronicle/docs/reference/rest)
- [UDM Schema Reference](https://cloud.google.com/chronicle/docs/reference/udm-field-list)
- [Chronicle Security Operations Overview](https://cloud.google.com/chronicle/docs/overview)
- [Chronicle Query Language Syntax](https://cloud.google.com/chronicle/docs/reference/yara-l-2-0-syntax)


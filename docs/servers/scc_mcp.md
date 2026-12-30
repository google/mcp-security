# Security Command Center (SCC) MCP Server

This server provides tools for interacting with Google Cloud Security Command Center (SCC) and Cloud Asset Inventory (CAI).

## Configuration

This server requires Google Cloud authentication to access SCC and CAI APIs:

1. **Set up Google Cloud Authentication** using one of these methods:
   - Application Default Credentials (ADC): `gcloud auth application-default login`
   - Service account key: Set `GOOGLE_APPLICATION_CREDENTIALS` environment variable
   - Workload Identity (for GKE deployments)

2. **Required IAM Permissions:**
   - Security Command Center: `roles/securitycenter.adminViewer` or `roles/securitycenter.adminEditor`
   - Cloud Asset Inventory: `roles/cloudasset.viewer`

3. **Enable Required APIs** in your Google Cloud Project:
   - Security Command Center API: `securitycenter.googleapis.com`
   - Cloud Asset Inventory API: `cloudasset.googleapis.com`

### MCP Server Configuration

Add the following configuration to your MCP client's settings file:

```json
    "scc-mcp": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/the/repo/server/scc",
        "run",
        "scc_mcp.py"
      ],
      "env": {}
    }
```

This server relies primarily on Google Cloud Authentication, which is typically set up system-wide rather than through environment variables in the configuration.

## Tools

- **`top_vulnerability_findings(project_id, max_findings=20)`**
    - **Description:** Lists the top ACTIVE, HIGH or CRITICAL severity findings of class VULNERABILITY for a specific project, sorted by Attack Exposure Score (descending). Includes the Attack Exposure score in the output if available. Aids prioritization for remediation.
    - **Parameters:**
        - `project_id` (required): The Google Cloud project ID (e.g., 'my-gcp-project').
        - `max_findings` (optional): The maximum number of findings to return. Defaults to 20.
    - **Returns:** A structured list of vulnerability findings with the following information for each:
        - Finding ID
        - Category
        - Severity
        - Attack Exposure Score (if available)
        - Resource Name
        - State
        - Description
        - First Observed Time
        - Last Observed Time

- **`get_finding_remediation(project_id, resource_name=None, category=None, finding_id=None)`**
    - **Description:** Gets the remediation steps (`nextSteps`) for a specific finding within a project, along with details of the affected resource fetched from Cloud Asset Inventory (CAI). The finding can be identified either by its `resource_name` and `category` (for ACTIVE findings) or directly by its `finding_id` (regardless of state).
    - **Parameters:**
        - `project_id` (required): The Google Cloud project ID (e.g., 'my-gcp-project').
        - `resource_name` (optional): The full resource name associated with the finding (e.g., `//container.googleapis.com/projects/my-project/locations/us-central1/clusters/my-cluster`). Required if `finding_id` is not provided.
        - `category` (optional): The category of the finding (e.g., `GKE_SECURITY_BULLETIN`). Required if `finding_id` is not provided.
        - `finding_id` (optional): The ID of the finding to search for directly (e.g., `finding123`). Required if `resource_name` and `category` are not provided.
    - **Returns:** A structured report containing:
        - Finding details (category, severity, description)
        - Next steps for remediation
        - Resource metadata from Cloud Asset Inventory
        - Links to relevant documentation

- **`group_findings(project_id=None, organization_id=None, folder_id=None, *, group_by, ...)`**
    - **Description:** Groups and counts Security Command Center findings by one or more fields (such as `category`, `severity`, `finding_class`, or `resource.type`) for a project, folder, or organization. Scans up to 10,000 groups before returning the top groups sorted by count; `more_groups_may_exist` is `True` when additional groups exist beyond the returned slice, and `total_findings` is a lower bound when `groups_scanned < total_groups` (or the 10,000-group scan cap is reached).
    - **Parameters:**
        - `project_id` (optional): Google Cloud project ID (e.g., `'my-gcp-project'`). Provide one of `project_id`, `folder_id`, or `organization_id`.
        - `organization_id` (optional): Google Cloud organization ID (e.g., `'123456789'`).
        - `folder_id` (optional): Google Cloud folder ID (e.g., `'987654321'`).
        - `group_by` (required, keyword-only): Comma-separated SCC finding fields to group by (e.g., `category`, `severity`, `finding_class`, `resource.type`, `resource.project_display_name`, `category,severity`).
        - `finding_class` (optional): Filter by finding class. Supports `OR` or comma-separated values (e.g., `'THREAT OR MISCONFIGURATION'`).
        - `severity` (optional): Filter by severity (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`). Supports `OR` or comma-separated values (e.g., `'HIGH OR CRITICAL'`).
        - `state` (optional): Filter by state (`ACTIVE`, `INACTIVE`). Defaults to `ACTIVE`. Set to `None` or empty string for all states.
        - `category` (optional): Filter by finding category (e.g., `PUBLIC_BUCKET_ACL`).
        - `resource_name` (optional): Filter by full resource name.
        - `resource_type` (optional): Filter by resource type (e.g., `google.compute.Instance`).
        - `mute` (optional): Filter by mute status (`MUTED`, `UNMUTED`, `UNDEFINED`).
        - `custom_filter` (optional): Raw SCC filter string appended with `AND`.
        - `max_groups` (optional): Maximum number of groups to return. Defaults to `50` (maximum `1000`).
        - `location` (optional): Google Cloud location for SCC v2. Defaults to `global`.
    - **Returns:** A summary containing:
        - `parent`: SCC v2 parent path queried
        - `group_by`: Grouping expression used
        - `groups`: Top groups (`{"properties": {...}, "count": <int>}`), sorted by count descending
        - `count`: Number of groups returned
        - `groups_scanned`: Number of groups scanned (up to 10,000)
        - `total_groups`: Total matching groups reported by SCC (or `groups_scanned` if unset)
        - `total_findings`: Total findings across the scanned groups
        - `filter_applied`: Effective SCC filter applied
        - `more_groups_may_exist`: Whether more groups exist beyond the returned results

## Usage Examples

### Example 1: Identifying Critical Vulnerabilities

To identify the most critical vulnerabilities in a project for prioritized remediation:

```
1. Call top_vulnerability_findings("my-project-id", 10)
2. Review the returned list, focusing on findings with high Attack Exposure Scores
3. For each critical finding, note the resource_name and category
```

Sample interaction:
```
User: What are the top critical vulnerabilities in my GCP project 'my-project-id'?

AI: I'll check for critical vulnerabilities in your project.

[AI uses the tool: top_vulnerability_findings("my-project-id", 10)]

Here are the top critical vulnerabilities in your project, sorted by exposure risk:

1. PUBLIC_BUCKET_ACL (Attack Exposure Score: 9.8)
   Resource: //storage.googleapis.com/projects/my-project-id/buckets/sensitive-data-bucket
   Description: Bucket has publicly accessible permissions

2. OPEN_FIREWALL (Attack Exposure Score: 8.6)
   Resource: //compute.googleapis.com/projects/my-project-id/global/firewalls/allow-all
   Description: Firewall rule allows unrestricted access
```

### Example 2: Getting Remediation Steps

To obtain detailed remediation guidance for a specific finding:

```
1. Identify the finding using top_vulnerability_findings
2. Call get_finding_remediation with the project_id and either:
   a. resource_name and category (for active findings)
   b. finding_id (for any finding state)
3. Follow the provided remediation steps to resolve the issue
```

Sample interaction:
```
User: How do I fix the PUBLIC_BUCKET_ACL vulnerability for my sensitive-data-bucket?

AI: I'll get the remediation steps for you.

[AI uses the tool: get_finding_remediation(
  project_id="my-project-id",
  resource_name="//storage.googleapis.com/projects/my-project-id/buckets/sensitive-data-bucket",
  category="PUBLIC_BUCKET_ACL"
)]

Here's how to fix this vulnerability:

1. Remove public access by updating bucket permissions:
   - Go to Cloud Storage > Buckets > sensitive-data-bucket
   - Click on "Permissions" tab
   - Remove entries with "allUsers" or "allAuthenticatedUsers"
   - Alternatively, use the gcloud command:
     `gcloud storage buckets remove-iam-policy-binding gs://sensitive-data-bucket --member=allUsers --role=objectViewer`

2. Consider using IAM Conditions to restrict access based on:
   - IP ranges
   - Time-based access
   - Resource attributes

3. Enable bucket-level access logs to monitor access patterns
```

### Example 3: Grouping Findings by Category and Severity

To get a count of active findings grouped by category and severity across an organization:

```
1. Call group_findings with a scope (organization_id, folder_id, or project_id) and a group_by expression
2. Review the returned groups sorted by count, along with total_groups and total_findings
3. Narrow the filters or raise max_groups (up to 1000) if more_groups_may_exist is True
```

Sample interaction:
```
User: Count all HIGH and CRITICAL active findings by category and severity in organization 123456789.

AI: I'll group those findings in organization 123456789 by category and severity.

[AI uses the tool: group_findings(
  organization_id="123456789",
  group_by="category,severity",
  severity="HIGH OR CRITICAL"
)]

Here is the finding breakdown for organization 123456789 (428 findings across 4 groups):

1. PUBLIC_BUCKET_ACL (CRITICAL): 194
2. OPEN_FIREWALL (HIGH): 132
3. ADMIN_SERVICE_ACCOUNT (HIGH): 71
4. OS_VULNERABILITY (CRITICAL): 31
```

## Additional Resources

- [Security Command Center Documentation](https://cloud.google.com/security-command-center/docs)
- [Understanding Attack Exposure Scores](https://cloud.google.com/security-command-center/docs/concepts-attack-path-and-exposure-concepts)
- [Cloud Asset Inventory Documentation](https://cloud.google.com/asset-inventory/docs)

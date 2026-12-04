# Google Threat Intelligence (GTI) MCP Server

This server provides tools for interacting with the Google Threat Intelligence (VirusTotal) API.

## Remote MCP Server for Google Threat Intelligence

If your organization has a Google Threat Intelligence Enterprise, Enterprise Plus, or active Proof-of-Concept (PoC) license and wants a zero-install stateless Streamable HTTP endpoint for multi-turn investigations at `https://www.virustotal.com/api/v3/agentspace/mcp/` (or if you want the 11 hosted indicator report and scan tools at `https://ai.virustotal.com/mcp` via browser OAuth 2.1 or a VTAI Agent Token without managing a static VirusTotal v3 API key), see the [Remote MCP Server for Google Threat Intelligence guide](../gti_remote_server.md). You can register the remote endpoints and this local `gti-mcp` server side by side under distinct server keys.

## Configuration

To use this server, you need a VirusTotal API key:

1. Register for a VirusTotal account at [virustotal.com](https://www.virustotal.com)
2. Navigate to your profile and obtain your API key
3. Add the API key to your MCP server configuration using environment variables

### MCP Server Configuration

Add the following configuration to your MCP client's settings file:

```json
"gti": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/the/repo/server/gti/gti_mcp",
        "run",
        "server.py"
      ],
      "env": {
        "VT_APIKEY": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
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
        "/path/to/the/repo/server/gti/gti_mcp",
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
VT_APIKEY=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
```

### Environment Variable Setup

Set up the environment variables in your system:

- `VT_APIKEY` (required): Your VirusTotal API key.
- `GTI_ALLOWED_UPLOAD_DIR` (optional): Absolute path to an existing local directory for file uploads. When set, registers the `analyse_file` tool and restricts uploads to regular files within this directory (must not be the filesystem root). If set to an invalid value (such as a relative path, non-existent path, non-directory, or filesystem root), the server raises a `ValueError` and refuses to start.

**For macOS/Linux:**
```bash
export VT_APIKEY="your-vt-api-key"
export GTI_ALLOWED_UPLOAD_DIR="/path/to/uploads"
```

**For Windows PowerShell:**
```powershell
$Env:VT_APIKEY = "your-vt-api-key"
$Env:GTI_ALLOWED_UPLOAD_DIR = "C:\path\to\uploads"
```

For more detailed instructions on setting up environment variables, refer to the [usage guide](../usage_guide.md).

## Tools

### Collections (Threats)

Threats like actors, malware, campaigns, reports, and vulnerabilities are modeled as "collections" in GTI.

- **`get_collection_report(id)`**: Retrieves a specific collection report by its ID (e.g., `report--<hash>`, `threat-actor--<hash>`).
- **`get_entities_related_to_a_collection(id, relationship_name, limit=10, descriptors_only=True)`**: Gets related entities (domains, files, IPs, URLs, other collections, MITRE ATT&CK techniques, or hunting rulesets) for a given collection ID. Set `descriptors_only=False` when querying `attack_techniques`. Valid values for `relationship_name` include:
  - `files`: Files associated with the collection
  - `domains`: Domains associated with the collection
  - `ip_addresses`: IP addresses associated with the collection
  - `urls`: URLs associated with the collection
  - `associations`: Associated threat collections across types
  - `attack_techniques`: MITRE ATT&CK techniques associated with the collection (requires `descriptors_only=False`)
  - `malware_families`: Related malware families
  - `threat_actors`: Related threat actors (also `suspected_threat_actors`)
  - `campaigns`: Related threat campaigns (also `software_toolkits`, `vulnerabilities`)
  - `reports`: Related threat intelligence reports
  - `hunting_rulesets`: Standard YARA hunting rulesets (file/payload matching, distinct from Chronicle YARA-L 2.0 SIEM UDM event detection rules) that identify the collection
- **`search_threats(query, limit=5, order_by="relevance-")`**: Performs a general search for threats (collections) using GTI query syntax. Supports filtering by `collection_type:"<type>"` within the query.
- **`search_campaigns(query, limit=10, order_by="relevance-")`**: Searches specifically for collections of type `campaign`.
- **`search_threat_actors(query, limit=10, order_by="relevance-")`**: Searches specifically for collections of type `threat-actor`.
- **`search_malware_families(query, limit=10, order_by="relevance-")`**: Searches specifically for collections of type `malware-family`.
- **`search_software_toolkits(query, limit=10, order_by="relevance-")`**: Searches specifically for collections of type `software-toolkit`.
- **`search_threat_reports(query, limit=10, order_by="relevance-")`**: Searches specifically for collections of type `report`.
- **`search_vulnerabilities(query, limit=10, order_by="relevance-")`**: Searches specifically for collections of type `vulnerability`.
- **`get_collection_timeline_events(id)`**: Retrieves curated timeline events for a collection (especially useful for campaigns and threat actors).

### Files

- **`get_file_report(hash)`**: Retrieves a comprehensive analysis report for a file based on its MD5, SHA1, or SHA256 hash.
- **`get_entities_related_to_a_file(hash, relationship_name, descriptors_only, limit=10)`**: Gets related entities (domains, IPs, URLs, behaviours, etc.) for a given file hash. Pass `descriptors_only=True` when the target object type is `file`, `domain`, `url`, `ip_address`, or `collection` (pass `descriptors_only=False` for `behaviours`). Valid values for `relationship_name` include:
  - `contacted_domains`: Domains contacted by the file
  - `contacted_ips`: IP addresses contacted by the file
  - `contacted_urls`: URLs accessed by the file
  - `dropped_files`: Files dropped by the file during execution
  - `execution_parents`: Parent processes that executed the file
  - `embedded_domains`: Domains embedded in the file
  - `behaviours`: Sandbox behavior reports
- **`get_file_behavior_report(file_behaviour_id)`**: Retrieves a specific sandbox behavior report for a file, identified by `{file_hash}_{sandbox_name}`.
- **`get_file_behavior_summary(hash)`**: Retrieves a summary of all sandbox behavior reports for a file hash.
- **`analyse_file(file_path)`**: Uploads and analyzes a local file in VirusTotal. Disabled by default; set `GTI_ALLOWED_UPLOAD_DIR` to an absolute directory path to enable uploads of regular files within that directory. Uploaded files are shared with the VirusTotal community.

### Intelligence Search

- **`search_iocs(query, limit=10, order_by="last_submission_date-")`**: Searches for Indicators of Compromise (files, URLs, domains, IPs) using advanced GTI query syntax. Supports entity-specific modifiers and ordering.

### Network Locations (Domains & IPs)

- **`get_domain_report(domain)`**: Retrieves a comprehensive analysis report for a domain.
- **`get_entities_related_to_a_domain(domain, relationship_name, descriptors_only, limit=10)`**: Gets related entities (files, resolutions, subdomains, URLs, etc.) for a given domain. Pass `descriptors_only=True` when the target object type is `file`, `domain`, `url`, `ip_address`, or `collection` (pass `descriptors_only=False` for `resolutions`). Valid values for `relationship_name` include:
  - `communicating_files`: Files that communicate with this domain
  - `referrer_files`: Files that refer to this domain
  - `resolutions`: DNS resolutions for this domain
  - `siblings`: Sibling domains
  - `subdomains`: Subdomains of this domain
  - `urls`: URLs associated with this domain
- **`get_ip_address_report(ip_address)`**: Retrieves a comprehensive analysis report for an IPv4 or IPv6 address.
- **`get_entities_related_to_an_ip_address(ip_address, relationship_name, descriptors_only, limit=10)`**: Gets related entities (files, resolutions, URLs, etc.) for a given IP address. Pass `descriptors_only=True` when the target object type is `file`, `domain`, `url`, `ip_address`, or `collection` (pass `descriptors_only=False` for `resolutions`). Valid values for `relationship_name` include:
  - `communicating_files`: Files that communicate with this IP
  - `downloaded_files`: Files downloaded from this IP
  - `referrer_files`: Files that refer to this IP
  - `resolutions`: DNS resolutions for this IP
  - `urls`: URLs associated with this IP

### URLs

- **`get_url_report(url)`**: Retrieves a comprehensive analysis report for a URL.
- **`get_entities_related_to_an_url(url, relationship_name, descriptors_only, limit=10)`**: Gets related entities (files, domains, IPs, redirects, etc.) for a given URL. Pass `descriptors_only=True` when the target object type is `file`, `domain`, `url`, `ip_address`, or `collection`. Valid values for `relationship_name` include:
  - `downloaded_files`: Files downloaded from this URL
  - `communicating_files`: Files that communicate with this URL
  - `redirecting_urls`: URLs that redirect to this URL
  - `redirects_to`: URLs that this URL redirects to

## Query Syntax Examples

GTI tools that accept a query parameter use specific syntax:

1. **Basic text search:**
   ```
   ransomware
   ```

2. **Type-specific filtering:**
   ```
   collection_type:"malware-family" AND name:emotet
   ```

3. **Date-based filtering:**
   ```
   collection_type:"threat-actor" AND last_modification_date:[2023-01-01 TO 2023-06-30]
   ```

4. **Combined filters:**
   ```
   collection_type:"campaign" AND targets:"financial" AND NOT name:emotet
   ```

5. **IOC search with specific attributes:**
   ```
   type:ip country:RU reputation:>7
   ```

For additional query syntax modifiers and search capabilities, refer to the VirusTotal documentation:
- File search modifiers: https://docs.virustotal.com/docs/file-search-modifiers
- Domain search modifiers: https://docs.virustotal.com/docs/domain-search-modifiers
- IP address search modifiers: https://docs.virustotal.com/docs/ip-address-search-modifiers
- URL search modifiers: https://docs.virustotal.com/docs/url-search-modifiers

## Usage Examples

### Example 1: Investigating a suspicious file

```
1. Get the file hash (MD5, SHA1, or SHA256)
2. Use get_file_report(hash) to retrieve analysis details
3. If malicious, use get_entities_related_to_a_file(hash, "contacted_domains", descriptors_only=True) to see network connections
4. Check get_file_behavior_summary(hash) for sandbox behavior details
```

### Example 2: Researching a threat actor

```
1. Use search_threat_actors("APT28") to find the threat actor
2. Get the full report with get_collection_report(id) using the returned ID
3. View timeline events with get_collection_timeline_events(id)
4. Explore related malware with get_entities_related_to_a_collection(id, "malware_families")
```

### Example 3: Domain investigation

```
1. Use get_domain_report("suspicious-domain.com") to get basic information
2. Check for malware using get_entities_related_to_a_domain("suspicious-domain.com", "communicating_files", descriptors_only=True)
3. Look for related subdomains with get_entities_related_to_a_domain("suspicious-domain.com", "subdomains", descriptors_only=True)
```

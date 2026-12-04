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
"""Google Security Operations MCP server.

This module implements the Security Operations MCP server to perform
security operations tasks using Chronicle, including natural language search.
"""

import logging
import os
from collections.abc import Callable
from typing import Any

import requests
from mcp.server.fastmcp import FastMCP
from secops import SecOpsClient

from secops_mcp.utils import (
    _validate_customer_id,
    _validate_project_id,
    _validate_region,
)

# Initialize FastMCP server with a descriptive name
server = FastMCP('Google Security Operations MCP server', log_level="ERROR")

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger('secops-mcp')

# Constants
USER_AGENT = 'secops-app/0.7.2'

# Default Chronicle configuration from environment variables
_IMPORT_PROJECT_ID = os.environ.get('CHRONICLE_PROJECT_ID', '')
_IMPORT_CUSTOMER_ID = os.environ.get('CHRONICLE_CUSTOMER_ID', '')
_IMPORT_REGION = os.environ.get('CHRONICLE_REGION', 'us')

DEFAULT_PROJECT_ID = _IMPORT_PROJECT_ID
DEFAULT_CUSTOMER_ID = _IMPORT_CUSTOMER_ID
DEFAULT_REGION = _IMPORT_REGION


def _get_allowed_chronicle_hosts(region: str) -> tuple[str, ...]:
    """Return trusted HTTPS hostnames for a validated Chronicle region."""
    _validate_region(region)
    return (
        f'{region}-chronicle.googleapis.com',
        f'chronicle.{region}.rep.googleapis.com',
    )


def _pin_chronicle_session_hosts(session: Any, region: str) -> None:
    """Pin a requests.Session to the validated region's Chronicle HTTPS hosts.

    Removes catch-all ``http://`` and ``https://`` adapters and mounts the
    existing HTTPS adapter strictly on ``https://<host>/`` prefixes so any
    request (or HTTP redirect) to an unlisted host, scheme, port, or ``@``
    userinfo fails closed with ``requests.exceptions.InvalidSchema`` before a
    socket opens. ``AuthorizedSession`` performs OAuth token refreshes on a
    separate ``_auth_request_session``, so token refresh continues to work.
    """
    allowed_hosts = _get_allowed_chronicle_hosts(region)
    if not isinstance(session, requests.Session):
        return
    adapters = getattr(session, 'adapters', None)
    if not isinstance(adapters, dict):
        return
    adapter = adapters.get('https://')
    if adapter is None:
        adapter = next(iter(adapters.values()), None)
    if adapter is None:
        adapter = requests.adapters.HTTPAdapter()
    adapters.clear()
    for host in allowed_hosts:
        session.mount(f'https://{host}/', adapter)


def _is_tenant_override_enabled() -> bool:
    """Return True only when CHRONICLE_ALLOW_TENANT_OVERRIDE is explicitly 'true'."""
    return (
        os.environ.get('CHRONICLE_ALLOW_TENANT_OVERRIDE', '').strip().lower()
        == 'true'
    )


def _get_pinned_value(
    env_name: str,
    module_val: str,
    import_val: str,
) -> str:
    """Return explicitly configured value from env or patched module state, or ''."""
    env_val = os.environ.get(env_name)
    if env_val is not None and env_val != '':
        return env_val
    if module_val != import_val and module_val != '':
        return module_val
    return ''


def _resolve_client_param(
    param_name: str,
    caller_value: str | None,
    pinned_value: str,
    validator: Callable[[str], str],
    allow_override: bool,
    fallback: str = '',
) -> str:
    """Resolve, validate, and enforce pinning for a Chronicle client parameter."""
    if caller_value is not None and not isinstance(caller_value, str):
        raise ValueError(f'Invalid {param_name}: expected a string.')

    if pinned_value != '':
        validator(pinned_value)

    if caller_value is None or caller_value == '':
        resolved = pinned_value if pinned_value != '' else fallback
        if resolved != '':
            validator(resolved)
        return resolved

    validator(caller_value)

    if (
        pinned_value != ''
        and caller_value != pinned_value
        and not allow_override
    ):
        raise ValueError(
            f'Overriding configured {param_name} is not permitted unless '
            f'CHRONICLE_ALLOW_TENANT_OVERRIDE=true is set.'
        )

    return caller_value


def get_chronicle_client(
    project_id: str | None = None,
    customer_id: str | None = None,
    region: str | None = None,
) -> Any:
    """Initialize and return a Chronicle client.

    Args:
        project_id: Google Cloud project ID (defaults to CHRONICLE_PROJECT_ID env var).
            When CHRONICLE_PROJECT_ID is configured, non-matching overrides are
            rejected unless CHRONICLE_ALLOW_TENANT_OVERRIDE=true is set.
        customer_id: Chronicle customer ID (defaults to CHRONICLE_CUSTOMER_ID env var).
            When CHRONICLE_CUSTOMER_ID is configured, non-matching overrides are
            rejected unless CHRONICLE_ALLOW_TENANT_OVERRIDE=true is set.
        region: Chronicle region (defaults to CHRONICLE_REGION env var or "us").
            When CHRONICLE_REGION is configured, non-matching overrides are
            rejected unless CHRONICLE_ALLOW_TENANT_OVERRIDE=true is set.

    Returns:
        Any: Initialized Chronicle client.

    Raises:
        ValueError: If required parameters are missing, malformed, or attempt to
            override a pinned environment setting without opt-in.
    """
    pinned_project_id = _get_pinned_value(
        'CHRONICLE_PROJECT_ID', DEFAULT_PROJECT_ID, _IMPORT_PROJECT_ID
    )
    pinned_customer_id = _get_pinned_value(
        'CHRONICLE_CUSTOMER_ID', DEFAULT_CUSTOMER_ID, _IMPORT_CUSTOMER_ID
    )
    pinned_region = _get_pinned_value(
        'CHRONICLE_REGION', DEFAULT_REGION, _IMPORT_REGION
    )
    allow_override = _is_tenant_override_enabled()

    resolved_project_id = _resolve_client_param(
        'project_id',
        project_id,
        pinned_project_id,
        _validate_project_id,
        allow_override,
    )
    resolved_customer_id = _resolve_client_param(
        'customer_id',
        customer_id,
        pinned_customer_id,
        _validate_customer_id,
        allow_override,
    )
    resolved_region = _resolve_client_param(
        'region',
        region,
        pinned_region,
        _validate_region,
        allow_override,
        fallback='us',
    )

    if not resolved_project_id or not resolved_customer_id:
        raise ValueError(
            'Chronicle project_id and customer_id must be provided either '
            'as parameters or through environment variables '
            '(CHRONICLE_PROJECT_ID, CHRONICLE_CUSTOMER_ID).'
        )
    service_account_path = (
        os.getenv('SECOPS_SA_PATH')
        or os.getenv('GOOGLE_APPLICATION_CREDENTIALS')
    )
    impersonate_service_account = (
        os.getenv('SECOPS_IMPERSONATE_SERVICE_ACCOUNT')
        or os.getenv('GOOGLE_IMPERSONATE_SERVICE_ACCOUNT')
    )

    auth_kwargs: dict[str, Any] = {}
    if service_account_path:
        auth_kwargs['service_account_path'] = service_account_path
    if impersonate_service_account:
        auth_kwargs['impersonate_service_account'] = impersonate_service_account

    client = SecOpsClient(**auth_kwargs)

    chronicle = client.chronicle(
        customer_id=resolved_customer_id,
        project_id=resolved_project_id,
        region=resolved_region,
    )
    _pin_chronicle_session_hosts(
        getattr(chronicle, 'session', None), resolved_region
    )
    return chronicle


# Import all tools
from secops_mcp.tools import *


def main() -> None:
    """Run the MCP server for SecOps tools.

    This function initializes and starts the MCP server with all the defined
    tools.
    """
    # Initialize and run the server
    server.run(transport='stdio')


if __name__ == '__main__':
    main()

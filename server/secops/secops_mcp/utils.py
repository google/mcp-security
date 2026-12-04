"""Utility functions for SecOps MCP."""

import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, List, Optional, Union
from urllib.parse import unquote, urlparse

from google.api_core import path_template

_API_VERSION_SUFFIX = re.compile(r"/v1(alpha|beta)?/?$")
_ALLOWED_API_VERSIONS = frozenset({"v1alpha", "v1beta", "v1"})

# Leading DNS label for "{region}-chronicle.googleapis.com".
# Max 53 chars so "{region}-chronicle" stays within the 63-char RFC 1035 limit.
_REGION_RE = re.compile(r"[a-z](?:[a-z0-9-]{0,51}[a-z0-9])?", re.ASCII)
_DISALLOWED_REGIONS = frozenset({"dev", "staging"})
_PROJECT_ID_RE = re.compile(r"[a-z0-9][a-z0-9.:-]{0,61}[a-z0-9]", re.ASCII)
_INSTANCE_SEGMENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,127}", re.ASCII)

_RESOURCE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}", re.ASCII)
_LOG_TYPE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,254}", re.ASCII)
_RULE_ID_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_-]{0,254}(?:@v_[0-9]+_[0-9]+)?", re.ASCII
)
_RULE_ID_WILDCARD_REV_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_-]{0,254}(?:@(?:v_[0-9]+_[0-9]+|-))?", re.ASCII
)


def _validate_region(region: str) -> str:
    """Validate Chronicle region identifier format."""
    if (
        not isinstance(region, str)
        or not _REGION_RE.fullmatch(region)
        or region in _DISALLOWED_REGIONS
    ):
        raise ValueError(
            "Invalid Chronicle region format: expected a lowercase ASCII "
            "Chronicle region identifier."
        )
    return region


def _validate_project_id(project_id: str) -> str:
    """Validate Google Cloud project ID format."""
    if (
        not isinstance(project_id, str)
        or ".." in project_id
        or not _PROJECT_ID_RE.fullmatch(project_id)
    ):
        raise ValueError("Invalid Google Cloud project_id format.")
    return project_id


def _validate_customer_id(customer_id: str) -> str:
    """Validate a Chronicle customer ID as a 32-char or 36-char hex UUID (any version)."""
    if not isinstance(customer_id, str) or len(customer_id) not in (32, 36):
        raise ValueError(
            "Invalid Chronicle customer_id format: expected a 32-char or 36-char UUID."
        )
    try:
        parsed = uuid.UUID(customer_id)
    except ValueError as exc:
        raise ValueError(
            "Invalid Chronicle customer_id format: expected a 32-char or 36-char UUID."
        ) from exc
    if customer_id.lower() not in (str(parsed), parsed.hex):
        raise ValueError(
            "Invalid Chronicle customer_id format: expected a 32-char or 36-char UUID."
        )
    return customer_id


def _extract_canonical_resource_id(
    value: str, *, collection: str, field_name: str
) -> str:
    """Validate a canonical AIP resource name via path_template and return its leaf ID."""
    if "\n" in value or "\r" in value:
        raise ValueError(f"Invalid {field_name} format.")
    tmpl = f"projects/*/locations/*/instances/*/{collection}/*"
    if not path_template.validate(tmpl, value):
        raise ValueError(f"Invalid {field_name} format.")
    parts = value.split("/")
    try:
        _validate_project_id(parts[1])
        _validate_region(parts[3])
    except ValueError as exc:
        raise ValueError(f"Invalid {field_name} format.") from exc
    if not _INSTANCE_SEGMENT_RE.fullmatch(parts[5]):
        raise ValueError(f"Invalid {field_name} format.")
    return parts[-1]


def _validate_resource_id(value: Any, field_name: str = "resource_id") -> str:
    """Validate a single-segment Chronicle resource identifier."""
    if (
        not isinstance(value, str)
        or not value
        or ".." in value
        or value.endswith(".")
        or not _RESOURCE_ID_RE.fullmatch(value)
    ):
        raise ValueError(f"Invalid {field_name} format.")
    return value


def _normalize_and_validate_resource_id(
    value: Any, *, collection: str, field_name: str
) -> str:
    """Validate a bare ID, short '<collection>/<id>', or canonical resource name."""
    if (
        not isinstance(value, str)
        or not value
        or ".." in value
        or "\n" in value
        or "\r" in value
    ):
        raise ValueError(f"Invalid {field_name} format.")
    if "/" not in value:
        return _validate_resource_id(value, field_name)
    if path_template.validate(f"{collection}/*", value):
        candidate = value.rsplit("/", 1)[1]
        return _validate_resource_id(candidate, field_name)
    candidate = _extract_canonical_resource_id(
        value, collection=collection, field_name=field_name
    )
    return _validate_resource_id(candidate, field_name)


def _validate_log_type(value: Any, *, allow_wildcard: bool = False) -> str:
    """Validate a Chronicle log_type path segment."""
    if not isinstance(value, str) or not value:
        raise ValueError("Invalid log_type format.")
    if allow_wildcard and value == "-":
        return value
    if not _LOG_TYPE_RE.fullmatch(value):
        raise ValueError("Invalid log_type format.")
    return value


def _validate_rule_id(
    value: Any, *, allow_wildcard_revision: bool = False
) -> str:
    """Validate a Chronicle rule_id (including optional @v_<sec>_<nsec> revision)."""
    pattern = (
        _RULE_ID_WILDCARD_REV_RE if allow_wildcard_revision else _RULE_ID_RE
    )
    if not isinstance(value, str) or not value or not pattern.fullmatch(value):
        raise ValueError("Invalid rule_id format.")
    return value


def _normalize_and_validate_rule_id(value: Any) -> str:
    """Validate a bare/versioned rule ID, short 'rules/<id>', or canonical rule name and return bare rule ID."""
    if (
        not isinstance(value, str)
        or not value
        or ".." in value
        or "\n" in value
        or "\r" in value
    ):
        raise ValueError("Invalid rule_id format.")
    if "/" not in value:
        _validate_rule_id(value, allow_wildcard_revision=False)
        return value.split("@", 1)[0]
    if path_template.validate("rules/*", value):
        candidate = value.split("/", 1)[1]
    else:
        candidate = _extract_canonical_resource_id(
            value, collection="rules", field_name="rule_id"
        )
    _validate_rule_id(candidate, allow_wildcard_revision=False)
    return candidate.split("@", 1)[0]

def parse_time_range(
    start_time: str | None,
    end_time: str | None,
    hours_back: int
) -> tuple[datetime, datetime]:
    """Parses ISO strings or defaults to hours_back.
    
    Args:
        start_time: ISO 8601 start time string (e.g. 2023-01-01T00:00:00Z).
        end_time: ISO 8601 end time string.
        hours_back: Fallback hours to look back if start_time is not provided.
        
    Returns:
        Tuple of (start_dt, end_dt) as timezone-aware datetime objects.
        
    Raises:
        ValueError: If the date strings are malformed or start_time is after end_time.
    """
    # Parse end_time if provided, otherwise default to now
    if end_time:
        end_dt = datetime.fromisoformat(end_time)
        if end_dt.tzinfo is None:
            end_dt = end_dt.replace(tzinfo=UTC)
    else:
        end_dt = datetime.now(UTC)

    # Parse start_time if provided
    if start_time:
        start_dt = datetime.fromisoformat(start_time)
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=UTC)
    else:
        # Fallback to hours_back from end_dt
        start_dt = end_dt - timedelta(hours=hours_back)
            
    if start_dt > end_dt:
        raise ValueError(f"Start time ({start_dt}) cannot be after end time ({end_dt})")
        
    return start_dt, end_dt


def parse_json_arg(
    value: Union[None, str, Dict[str, Any], List[Any]],
    name: str,
) -> Union[None, Dict[str, Any], List[Any]]:
    """Accept a JSON object/array passed either natively or as a JSON string.

    MCP clients differ in whether they pass structured arguments as JSON
    values or as JSON-encoded strings. This normalizes both forms.

    Args:
        value: The raw argument value.
        name: Argument name used in error messages.

    Returns:
        The parsed dict/list, or None when value is None or empty string.

    Raises:
        ValueError: If value is a string that is not valid JSON.
    """
    if value is None or value == "":
        return None
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError as e:
            raise ValueError(f"{name} must be valid JSON: {e}") from e
    raise ValueError(f"{name} must be a JSON object/array or JSON string")


def _has_control_or_space(value: str) -> bool:
    """Return True if value contains ASCII control characters or whitespace."""
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in value)


def _validate_chronicle_base_url(base_url: str, chronicle: Any = None) -> str:
    """Validate that a Chronicle API base URL uses HTTPS on a valid regional host."""
    if not isinstance(base_url, str) or not base_url or _has_control_or_space(base_url):
        raise ValueError("Invalid Chronicle base URL.")
    if "\\" in base_url:
        raise ValueError("Invalid Chronicle base URL.")
    parsed = urlparse(base_url)
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is not None
        or parsed.params
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Invalid Chronicle base URL.")

    host = (parsed.hostname or "").lower()
    if host.endswith("-chronicle.googleapis.com"):
        region = host[: -len("-chronicle.googleapis.com")]
    elif host.startswith("chronicle.") and host.endswith(".rep.googleapis.com"):
        region = host[len("chronicle.") : -len(".rep.googleapis.com")]
    else:
        raise ValueError("Invalid Chronicle API host.")

    _validate_region(region)

    if chronicle is not None:
        client_region = getattr(chronicle, "region", None)
        if isinstance(client_region, str) and client_region:
            _validate_region(client_region)
            if region != client_region:
                raise ValueError(
                    "Chronicle base URL region does not match client region."
                )

    return base_url.rstrip("/")


def _validate_api_request_path(path: str, instance_id: str) -> str:
    """Validate a Chronicle REST request path against traversal and injection."""
    if not isinstance(path, str) or not path:
        raise ValueError("Invalid Chronicle API request path.")

    candidate = path
    for _ in range(3):
        if (
            _has_control_or_space(candidate)
            or "?" in candidate
            or "#" in candidate
            or "\\" in candidate
            or "//" in candidate
            or candidate.startswith("//")
        ):
            raise ValueError("Invalid Chronicle API request path.")
        segments = candidate.lstrip("/").split("/")
        if any(seg in (".", "..") or ".." in seg for seg in segments):
            raise ValueError("Invalid Chronicle API request path.")
        decoded = unquote(candidate)
        if decoded == candidate:
            break
        candidate = decoded
    else:
        raise ValueError("Invalid Chronicle API request path.")

    if path.startswith("projects/"):
        normalized_instance = instance_id.strip("/")
        if not (
            path == normalized_instance
            or path.startswith(f"{normalized_instance}/")
            or path.startswith(f"{normalized_instance}:")
        ):
            raise ValueError(
                "Request path does not match the active Chronicle instance."
            )

    return path


def _validate_canonical_instance_match(
    value: str, chronicle: Any, field_name: str
) -> None:
    """Verify a canonical resource name belongs to the active Chronicle instance."""
    if not isinstance(value, str) or not value.startswith("projects/"):
        return
    active_instance = getattr(chronicle, "instance_id", None)
    if isinstance(active_instance, str) and active_instance:
        prefix = active_instance.strip("/")
        if not value.startswith(f"{prefix}/"):
            raise ValueError(
                f"Invalid {field_name}: does not match the active Chronicle instance."
            )


def instance_base_url(chronicle: Any, api_version: str = "v1alpha") -> str:
    """Return ``https://<region>-chronicle.googleapis.com/<version>/<instance>``.

    Works across ``secops`` SDK releases: newer releases expose
    ``chronicle.base_url`` as a callable ``BaseUrl`` object that accepts an API
    version, older releases expose a plain string ending in ``/v1alpha``.
    """
    if api_version not in _ALLOWED_API_VERSIONS:
        raise ValueError(f"Invalid Chronicle API version: {api_version!r}")
    base = chronicle.base_url
    if callable(base):
        base = base(api_version)
    else:
        base = _API_VERSION_SUFFIX.sub(f"/{api_version}", str(base).rstrip("/"))
    validated_base = _validate_chronicle_base_url(base, chronicle)
    instance_id = getattr(chronicle, "instance_id", "")
    if (
        not isinstance(instance_id, str)
        or not instance_id
        or _has_control_or_space(instance_id)
        or "?" in instance_id
        or "#" in instance_id
        or "\\" in instance_id
        or ".." in instance_id
        or "//" in instance_id
    ):
        raise ValueError("Invalid Chronicle instance_id.")
    return f"{validated_base}/{instance_id.strip('/')}"


def chronicle_api_request(
    chronicle: Any,
    method: str,
    path: str,
    *,
    api_version: str = "v1alpha",
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Dict[str, Any]] = None,
    timeout: int = 120,
) -> Dict[str, Any]:
    """Issue an authenticated Chronicle REST call relative to the instance.

    Args:
        chronicle: Chronicle client from ``get_chronicle_client``.
        method: HTTP method (``GET``, ``POST``, ``PATCH``, ``DELETE``).
        path: Path after ``.../instances/{instance}``. May start with ``/``
            (sub-resource, e.g. ``/nativeDashboards``) or be a custom verb on
            the instance itself (e.g. ``legacySoarDashboard:legacyGetDashboard``).
            Absolute resource names beginning with ``projects/`` must match
            the active ``chronicle.instance_id``.
        api_version: ``v1alpha`` (default), ``v1beta`` or ``v1``.
        params: Optional query parameters. ``None`` values are dropped.
        json_body: Optional JSON request body.
        timeout: Request timeout in seconds.

    Returns:
        The decoded JSON response (``{}`` for empty bodies).

    Raises:
        ValueError: If ``api_version``, the resolved Chronicle host, or
            ``path`` fails validation.
        RuntimeError: On non-2xx responses, with status and body included.
    """
    base = instance_base_url(chronicle, api_version)
    validated_path = _validate_api_request_path(path, chronicle.instance_id)
    if validated_path.startswith("projects/"):
        url = f"{base.rsplit('/projects/', 1)[0]}/{validated_path}"
    elif validated_path.startswith("/"):
        url = f"{base}{validated_path}"
    else:
        url = f"{base}/{validated_path}"

    clean_params = (
        {k: v for k, v in params.items() if v is not None} if params else None
    )
    response = chronicle.session.request(
        method,
        url,
        params=clean_params,
        json=json_body,
        timeout=timeout,
    )
    if response.status_code >= 400:
        raise RuntimeError(
            f"Chronicle API {method} {url} failed with status "
            f"{response.status_code}: {response.text}"
        )
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError:
        return {"raw": response.text}

"""Utility functions for SecOps MCP."""

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from google.api_core import path_template

# Leading DNS label for "{region}-chronicle.googleapis.com".
# Max 53 chars so "{region}-chronicle" stays within the 63-char RFC 1035 limit.
_REGION_RE = re.compile(r"[a-z](?:[a-z0-9-]{0,51}[a-z0-9])?", re.ASCII)
_DISALLOWED_REGIONS = frozenset({"dev", "staging"})
_PROJECT_ID_RE = re.compile(r"[a-z0-9][a-z0-9.:-]{0,61}[a-z0-9]", re.ASCII)
_INSTANCE_SEGMENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,127}", re.ASCII)

_RESOURCE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}", re.ASCII)
_COLLECTION_SEGMENT_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*", re.ASCII)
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
    return parts[7]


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
        candidate = value.split("/", 1)[1]
        return _validate_resource_id(candidate, field_name)
    candidate = _extract_canonical_resource_id(
        value, collection=collection, field_name=field_name
    )
    return _validate_resource_id(candidate, field_name)


def _extract_and_validate_path_segment(
    value: Any,
    *,
    collection: str | None = None,
    field_name: str = "resource_id",
    allow_wildcard: bool = False,
    instance_id: str | None = None,
) -> str:
    """Extract and validate a single path-segment resource identifier.

    Accepts a bare single-segment ID (or ``"-"`` when ``allow_wildcard`` is
    True), a short ``<collection>/<id>`` pair, or a canonical Chronicle
    resource name containing ``<collection>/<id>`` (including nested
    sub-resources) while rejecting path separators, parent traversal, query,
    fragment, percent-encoding, and control characters.
    """
    if (
        not isinstance(value, str)
        or not value
        or ".." in value
        or "?" in value
        or "#" in value
        or "\\" in value
        or "%" in value
        or "//" in value
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in value)
    ):
        raise ValueError(f"Invalid {field_name} format.")

    if allow_wildcard and value == "-":
        return "-"

    if "/" not in value:
        return _validate_resource_id(value, field_name)

    if collection is None:
        raise ValueError(f"Invalid {field_name} format.")

    parts = value.split("/")
    if any(not seg or seg in (".", "..") for seg in parts):
        raise ValueError(f"Invalid {field_name} format.")

    if len(parts) == 2 and parts[0] == collection:
        leaf = parts[1]
        if allow_wildcard and leaf == "-":
            return "-"
        return _validate_resource_id(leaf, field_name)

    if (
        len(parts) >= 8
        and parts[0] == "projects"
        and parts[2] == "locations"
        and parts[4] == "instances"
    ):
        try:
            _validate_project_id(parts[1])
            _validate_region(parts[3])
        except ValueError as exc:
            raise ValueError(f"Invalid {field_name} format.") from exc
        if not _INSTANCE_SEGMENT_RE.fullmatch(parts[5]):
            raise ValueError(f"Invalid {field_name} format.")
        if isinstance(instance_id, str) and instance_id:
            prefix = f"projects/{parts[1]}/locations/{parts[3]}/instances/{parts[5]}"
            if prefix != instance_id.strip("/"):
                raise ValueError(
                    f"Invalid {field_name}: does not match the active Chronicle instance."
                )

        tail = parts[6:]
        if len(tail) % 2 != 0:
            raise ValueError(f"Invalid {field_name} format.")

        matched: str | None = None
        for idx in range(0, len(tail), 2):
            col_seg, id_seg = tail[idx], tail[idx + 1]
            if not _COLLECTION_SEGMENT_RE.fullmatch(col_seg):
                raise ValueError(f"Invalid {field_name} format.")
            is_last = idx == len(tail) - 2
            if id_seg == "-" and (not is_last or allow_wildcard):
                pass
            else:
                _validate_resource_id(id_seg, field_name)
            if col_seg == collection:
                matched = id_seg

        if matched is None:
            raise ValueError(f"Invalid {field_name} format.")
        if allow_wildcard and matched == "-":
            return "-"
        return _validate_resource_id(matched, field_name)

    raise ValueError(f"Invalid {field_name} format.")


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

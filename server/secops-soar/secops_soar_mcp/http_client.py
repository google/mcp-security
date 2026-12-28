# Copyright 2025 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""HTTP client for making requests to the SecOps SOAR API."""

import asyncio
import json
import ssl
import urllib.parse
from typing import Any

import aiohttp
from yarl import URL

from logger_utils import get_logger
from secops_soar_mcp.utils import consts

logger = get_logger(__name__)


_MAX_ERROR_DETAIL = 500
_MAX_REDIRECTS = 10
_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_ALLOWED_REDIRECT_SCHEMES = frozenset({"http", "https"})
_UNKNOWN_OUTCOME_NOTE = (
    ". The request may have reached SOAR, so the outcome is unknown;"
    " check SOAR before retrying."
)


class SoarApiError(Exception):
    """A SOAR API request failed with an HTTP error status or a transport error."""


async def _error_detail(response: aiohttp.ClientResponse) -> str:
    """Returns ': <start of the response body>' for an error message, or ''."""
    try:
        body = (await response.text()).strip()
    except (aiohttp.ClientError, UnicodeDecodeError, TimeoutError):
        return ""
    if not body:
        return ""
    if len(body) > _MAX_ERROR_DETAIL:
        body = body[:_MAX_ERROR_DETAIL] + "..."
    return ": " + body


def _transport_error_message(
    method: str,
    path: str,
    error: Exception,
    *,
    sent_prior_request: bool = False,
) -> str:
    """Describes a transport failure without the URL, which aiohttp puts in
    some exception messages together with the query string."""
    reason = type(error).__name__
    strerror = getattr(error, "strerror", None)
    if strerror:
        reason += f" ({strerror})"
    message = f"SOAR API {method} {path} failed: {reason}"
    # A connection that was never made cannot have changed anything. Any other
    # failure, or any failure after an earlier redirect hop, may come after
    # SOAR received the request, so a write may have run.
    if method != "GET" and (
        sent_prior_request
        or not isinstance(
            error, (aiohttp.ClientConnectorError, aiohttp.ConnectionTimeoutError)
        )
    ):
        message += _UNKNOWN_OUTCOME_NOTE
    return message


def _origin(url: URL) -> tuple[str, str, int] | None:
    """Returns (scheme, raw_host, port) for an HTTP(S) URL with a host and port.

    Uses the effective port so https://host:443 and https://host count as the
    same origin, and returns None for non-HTTP(S) schemes or missing host/port.
    """
    scheme = url.scheme.lower()
    if (
        scheme not in _ALLOWED_REDIRECT_SCHEMES
        or not url.raw_host
        # yarl 1.17 falls back to the scheme default port when explicit port is 0.
        or url.explicit_port == 0
        or not url.port
    ):
        return None
    return (scheme, url.raw_host.lower(), url.port)


def _origin_text(origin: tuple[str, str, int]) -> str:
    """Scheme, host and port only: no user info, path or query string."""
    scheme, host, port = origin
    if ":" in host:
        host = f"[{host}]"
    return f"{scheme}://{host}:{port}"


def _resolve_redirect_target(
    response: aiohttp.ClientResponse,
    initial_origin: tuple[str, str, int],
    method: str,
    path: str,
    outcome_note: str,
) -> URL:
    """Validates and resolves a redirect Location to the initial origin."""
    locations = response.headers.getall("Location", ())
    if len(locations) > 1:
        raise SoarApiError(
            f"SOAR API {method} {path} returned multiple Location headers{outcome_note}"
        )
    location = locations[0].strip() if locations else ""
    if not location:
        raise SoarApiError(
            f"SOAR API {method} {path} returned a redirect"
            f" without Location{outcome_note}"
        )
    invalid_location = (
        f"SOAR API {method} {path} returned a redirect"
        f" with an invalid Location{outcome_note}"
    )
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in location):
        raise SoarApiError(invalid_location)
    try:
        parsed = URL(location)
        if parsed.scheme and (
            parsed.scheme.lower() not in _ALLOWED_REDIRECT_SCHEMES
            or not parsed.raw_host
        ):
            raise ValueError("unsupported redirect target")
        target = parsed if parsed.scheme else response.url.join(parsed)
        target_origin = _origin(target)
    except ValueError as e:
        raise SoarApiError(invalid_location) from e
    if target_origin is None:
        raise SoarApiError(invalid_location)
    if target_origin != initial_origin:
        raise SoarApiError(
            f"SOAR API {method} {path} refused a"
            " cross-origin redirect to"
            f" {_origin_text(target_origin)}; if SOAR has moved"
            f" there, update SOAR_URL to that address{outcome_note}"
        )
    if (
        parsed.raw_user is not None
        or parsed.raw_password is not None
        or target.raw_user is not None
        or target.raw_password is not None
    ):
        raise SoarApiError(invalid_location)
    return target


class HttpClient:
    """HTTP client for making requests to the SecOps SOAR API."""

    def __init__(self, base_url: str, app_key: str):
        self.base_url = base_url
        self.app_key = app_key
        self._session = None

    @staticmethod
    def _validate_endpoint(endpoint: str) -> str:
        """Validates that an API endpoint is a normalized relative path."""
        if not isinstance(endpoint, str) or not endpoint:
            raise ValueError("Invalid SOAR endpoint: expected non-empty string.")
        if not endpoint.startswith("/") or endpoint.startswith("//"):
            raise ValueError(
                "Invalid SOAR endpoint: expected relative path starting with '/'."
            )
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in endpoint):
            raise ValueError(
                "Invalid SOAR endpoint: unexpected whitespace or control characters."
            )
        if "#" in endpoint or "\\" in endpoint:
            raise ValueError("Invalid SOAR endpoint: unexpected path characters.")

        raw_path, _, _ = endpoint.partition("?")
        for seg in raw_path.split("/")[1:]:
            if seg in (".", "..") or ".." in seg:
                raise ValueError(
                    "Invalid SOAR endpoint: normalized relative path required."
                )
            current = seg
            for _ in range(4):
                unquoted = urllib.parse.unquote(current)
                if (
                    unquoted in (".", "..")
                    or ".." in unquoted
                    or any(ch in unquoted for ch in ("/", "\\", "?", "#"))
                    or any(
                        ord(ch) < 0x20 or ord(ch) == 0x7F for ch in unquoted
                    )
                ):
                    raise ValueError(
                        "Invalid SOAR endpoint: normalized relative path required."
                    )
                if unquoted == current:
                    break
                current = unquoted
            else:
                if urllib.parse.unquote(current) != current:
                    raise ValueError(
                        "Invalid SOAR endpoint: normalized relative path required."
                    )
        return endpoint

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(trust_env=True)
        return self._session

    async def _get_headers(self):
        headers = {}
        if self.app_key:
            headers["AppKey"] = self.app_key
        return headers

    async def get(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
    ):
        """Makes a GET request to the specified endpoint.

        Args:
            endpoint: The API endpoint to send the request to.
            params: Query parameters as a dictionary.

        Returns:
            The response as a JSON object, or None if the response body is
            empty or not JSON.

        Raises:
            SoarApiError: The API returned an HTTP error status, or the
                request failed in transport (connection error, timeout).
        """
        return await self._request("GET", endpoint, params=params)

    async def post(
        self,
        endpoint: str,
        req: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ):
        """Makes a POST request to the specified endpoint.

        Args:
            endpoint: The API endpoint to send the request to.
            req: The request body as a dictionary.
            params: Query parameters as a dictionary.

        Returns:
            The response as a JSON object, or None if the response body is
            empty or not JSON.

        Raises:
            SoarApiError: The API returned an HTTP error status, or the
                request failed in transport (connection error, timeout).
        """
        return await self._request("POST", endpoint, json=req, params=params)

    async def patch(
        self,
        endpoint: str,
        req: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ):
        """Makes a PATCH request to the specified endpoint.

        Args:
            endpoint: The API endpoint to send the request to.
            req: The request body as a dictionary.
            params: Query parameters as a dictionary.

        Returns:
            The response as a JSON object, or None if the response body is
            empty or not JSON.

        Raises:
            SoarApiError: The API returned an HTTP error status, or the
                request failed in transport (connection error, timeout).
        """
        return await self._request("PATCH", endpoint, json=req, params=params)

    async def _request(self, method: str, endpoint: str, **kwargs: Any):
        endpoint = self._validate_endpoint(endpoint)
        # The query string can carry page tokens; keep it out of error text.
        path = endpoint.partition("?")[0]
        if not self.base_url:
            raise SoarApiError(
                f"SOAR URL is not configured; set the {consts.ENV_SOAR_URL} "
                "environment variable."
            )
        headers = await self._get_headers()
        session = self._get_session()
        url: str | URL = self.base_url + endpoint
        request_method = method
        request_kwargs = kwargs.copy()
        redirects = 0
        initial_origin: tuple[str, str, int] | None = None
        outcome_note = _UNKNOWN_OUTCOME_NOTE if method != "GET" else ""
        timeout = getattr(session, "timeout", None)
        total_timeout = (
            timeout.total
            if isinstance(timeout, aiohttp.ClientTimeout)
            and timeout.total is not None
            and timeout.total > 0
            else None
        )
        try:
            async with asyncio.timeout(total_timeout):
                while True:
                    send = getattr(session, request_method.lower())
                    async with send(
                        url,
                        headers=headers,
                        allow_redirects=False,
                        **request_kwargs,
                    ) as response:
                        if response.status in _REDIRECT_STATUSES:
                            if initial_origin is None:
                                initial_origin = _origin(response.url)
                                if initial_origin is None:
                                    raise SoarApiError(
                                        f"SOAR API {method} {path} returned a redirect"
                                        f" with an invalid Location{outcome_note}"
                                    )
                            target = _resolve_redirect_target(
                                response,
                                initial_origin,
                                method,
                                path,
                                outcome_note,
                            )
                            redirects += 1
                            if redirects >= _MAX_REDIRECTS:
                                raise SoarApiError(
                                    f"SOAR API {method} {path} failed:"
                                    f" TooManyRedirects{outcome_note}"
                                )
                            url = target
                            request_kwargs.pop("params", None)
                            if response.status == 303 or (
                                response.status in (301, 302)
                                and request_method == "POST"
                            ):
                                request_method = "GET"
                                request_kwargs.pop("json", None)
                            continue
                        try:
                            response.raise_for_status()
                        except aiohttp.ClientResponseError as e:
                            status = f"HTTP {e.status} {e.message}".rstrip()
                            raise SoarApiError(
                                f"SOAR API {method} {path} returned {status}"
                                + await _error_detail(response)
                            ) from e
                        data = await response.content.read()
                        charset = response.charset or "utf-8"
                        break
        except (ssl.SSLError, aiohttp.ClientSSLError):
            # Don't mask certificate configuration problems as a plain
            # "no data" result; callers need to see and report on these.
            raise
        except (aiohttp.ClientError, TimeoutError) as e:
            raise SoarApiError(
                _transport_error_message(
                    method, path, e, sent_prior_request=redirects > 0
                )
            ) from e
        if not data.strip():
            return None
        try:
            return json.loads(data.decode(charset))
        except (ValueError, LookupError) as e:
            logger.debug("Response from %s %s is not JSON: %s", method, path, e)
            return None

    async def close(self):
        if self._session is not None:
            await self._session.close()

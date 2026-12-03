"""Read-only clients for the U.S. College Scorecard and BLS APIs.

These clients return provider payloads unchanged. They do not normalize data,
write to Elasticsearch, or modify NexusOps analytical schemas.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class ApiRequestError(RuntimeError):
    """A safe, provider-aware error for failed external API requests."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        status_code: int | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code
        self.details = details


Transport = Callable[[str, str, dict[str, str], bytes | None, float], Any]


def _stdlib_transport(
    url: str,
    method: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
) -> Any:
    request = Request(url, data=body, headers=headers, method=method)
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _request_json(
    *,
    provider: str,
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 20.0,
    transport: Transport | None = None,
) -> dict[str, Any]:
    if timeout <= 0:
        raise ValueError("timeout must be positive")

    encoded_body = (
        json.dumps(body).encode("utf-8") if body is not None else None
    )
    request_headers = {"Accept": "application/json"}
    if encoded_body is not None:
        request_headers["Content-Type"] = "application/json"
    if headers:
        request_headers.update(headers)

    send = transport or _stdlib_transport
    try:
        payload = send(
            url, method, request_headers, encoded_body, timeout
        )
    except HTTPError as exc:
        # Do not include the request URL: it may contain an API key.
        raise ApiRequestError(
            provider,
            f"{provider} returned HTTP {exc.code}.",
            status_code=exc.code,
        ) from exc
    except URLError as exc:
        raise ApiRequestError(
            provider, f"{provider} connection failed: {exc.reason}"
        ) from exc
    except (TimeoutError, OSError) as exc:
        raise ApiRequestError(
            provider, f"{provider} request failed: {type(exc).__name__}."
        ) from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ApiRequestError(
            provider, f"{provider} returned invalid JSON."
        ) from exc

    if not isinstance(payload, dict):
        raise ApiRequestError(
            provider, f"{provider} returned an unexpected JSON shape."
        )
    return payload

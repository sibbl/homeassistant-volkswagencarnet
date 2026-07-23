"""Async client for the Volkswagen/CARIAD BFF API."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
import logging
import secrets
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from aiohttp import ClientError, ClientResponse, ClientSession

_LOGGER = logging.getLogger(__name__)

OIDC_BASE = "https://emea.bff.cariad.digital/auth/v1/idk/oidc/"
VEHICLE_V1 = "https://emea.bff.cariad.digital/vehicle/v1/"
VEHICLE_V2 = "https://emea.bff.cariad.digital/vehicle/v2/"
CLIENT_ID = "a24fba63-34b3-4d43-b181-942111e6bda8@apps_vw-dilab_com"
REDIRECT_URI = "weconnect://authenticated"
SCOPES = "openid profile badge dealers cars vin"

TokenCallback = Callable[[dict[str, Any]], Awaitable[None] | None]


class VolkswagenError(Exception):
    """Base error for the BFF client."""


class VolkswagenNetworkError(VolkswagenError):
    """Network communication failed."""


class VolkswagenAuthError(VolkswagenError):
    """Authentication is missing or invalid."""


class VolkswagenAttestationError(VolkswagenAuthError):
    """Volkswagen requires app attestation."""


class VolkswagenUnsupportedError(VolkswagenError):
    """The operation is not supported for this vehicle."""


class VolkswagenRateLimitError(VolkswagenError):
    """The service rate limit was exceeded."""

    def __init__(self, retry_after: float) -> None:
        super().__init__(f"Volkswagen rate limit reached; retry after {retry_after:g}s")
        self.retry_after = retry_after


class VolkswagenSpinError(VolkswagenError):
    """An S-PIN was required or rejected."""


class VolkswagenInProgressError(VolkswagenError):
    """A conflicting command is already in progress."""


class VolkswagenApiError(VolkswagenError):
    """An HTTP or BFF envelope error."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(slots=True)
class OAuthState:
    """Transient values used for one authorization request."""

    state: str
    nonce: str
    authorization_url: str


def _jwt_exp(token: str | None) -> float | None:
    """Read exp from a JWT without treating it as verified identity data."""
    if not token:
        return None
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        value = json.loads(base64.urlsafe_b64decode(payload))
        return float(value["exp"])
    except (ValueError, KeyError, IndexError, json.JSONDecodeError):
        return None


def decode_envelope(payload: Any) -> Any:
    """Decode a BFF response, accepting direct and enveloped success payloads."""
    if not isinstance(payload, dict):
        return payload
    if "error" in payload and payload["error"] not in (None, {}, []):
        # Do not reflect arbitrary server payload text: errors have historically
        # included request context, which can contain vehicle/account data.
        raise VolkswagenApiError("Volkswagen API returned an application error")
    if "data" in payload:
        return payload["data"]
    return payload


class CariadBffClient:
    """Small async OAuth and vehicle API client."""

    def __init__(
        self,
        session: ClientSession,
        *,
        tokens: dict[str, Any] | None = None,
        language: str = "de-DE",
        token_callback: TokenCallback | None = None,
    ) -> None:
        self._session = session
        self._tokens = dict(tokens or {})
        self._language = language or "de-DE"
        self._token_callback = token_callback
        self._refresh_lock = asyncio.Lock()
        self._rate_limited_until = 0.0
        self._discovery: dict[str, Any] | None = None
        self._discovery_expires = datetime.min.replace(tzinfo=UTC)

    @property
    def tokens(self) -> dict[str, Any]:
        """Return a copy suitable for config-entry persistence."""
        return dict(self._tokens)

    @property
    def logged_in(self) -> bool:
        """Return whether reusable authorization is available."""
        return bool(
            self._tokens.get("access_token") or self._tokens.get("refresh_token")
        )

    async def _notify_tokens(self) -> None:
        if self._token_callback is not None:
            result = self._token_callback(self.tokens)
            if asyncio.iscoroutine(result):
                await result

    async def discovery(self) -> dict[str, Any]:
        """Fetch and cache OIDC discovery metadata for twelve hours."""
        now = datetime.now(UTC)
        if self._discovery is not None and now < self._discovery_expires:
            return self._discovery
        try:
            async with self._session.get(
                f"{OIDC_BASE}openid-configuration",
                headers={"Accept": "application/json"},
            ) as response:
                payload = await self._json(response)
                if response.status >= 400:
                    raise VolkswagenAuthError(
                        f"OIDC discovery failed (HTTP {response.status})"
                    )
        except ClientError:
            raise VolkswagenNetworkError("Could not reach Volkswagen login") from None
        self._discovery = payload if isinstance(payload, dict) else {}
        self._discovery_expires = now + timedelta(hours=12)
        return self._discovery

    async def create_authorization(self) -> OAuthState:
        """Create an authorization URL with CSRF state and OIDC nonce."""
        discovery = await self.discovery()
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        endpoint = discovery.get("authorization_endpoint", f"{OIDC_BASE}authorize")
        query = urlencode(
            {
                "client_id": CLIENT_ID,
                "scope": SCOPES,
                "response_type": "code",
                "nonce": nonce,
                "redirect_uri": REDIRECT_URI,
                "state": state,
            }
        )
        return OAuthState(state, nonce, f"{endpoint}?{query}")

    @staticmethod
    def authorization_code(callback_url: str, expected_state: str) -> str:
        """Validate a pasted custom-scheme callback and return its code."""
        parsed = urlparse(callback_url.strip())
        query = parse_qs(parsed.query or parsed.fragment)
        if parsed.scheme != "weconnect":
            raise VolkswagenAuthError(
                "Paste the complete weconnect://authenticated callback URL"
            )
        if query.get("state", [None])[0] != expected_state:
            raise VolkswagenAuthError("Authorization state did not match; start again")
        if "error" in query:
            raise VolkswagenAuthError(query.get("error_description", query["error"])[0])
        code = query.get("code", [None])[0]
        if not code:
            raise VolkswagenAuthError("The callback URL contains no authorization code")

        # IdentityKit wraps the one-time OAuth code in a signed JWT callback value.
        # The token endpoint expects the inner opaque `code` claim, not the JWT.
        try:
            parts = code.split(".")
            if len(parts) == 3:
                payload_part = parts[1] + "=" * (-len(parts[1]) % 4)
                payload = json.loads(base64.urlsafe_b64decode(payload_part))
                inner_code = payload.get("code")
                if payload.get("jtt") == "authorization_code" and isinstance(
                    inner_code, str
                ):
                    return inner_code
        except (ValueError, TypeError, json.JSONDecodeError):
            pass
        return code

    async def exchange_code(self, code: str) -> dict[str, Any]:
        """Exchange an authorization code for tokens."""
        return await self._token_request(
            {
                "client_id": CLIENT_ID,
                "redirect_uri": REDIRECT_URI,
                "code": code,
                "grant_type": "authorization_code",
            }
        )

    async def refresh(self, rejected_access_token: str | None = None) -> dict[str, Any]:
        """Serialize refreshes so concurrent requests reuse one result."""
        async with self._refresh_lock:
            if (
                rejected_access_token is not None
                and self._tokens.get("access_token") != rejected_access_token
            ):
                return self.tokens
            expires_at = self._tokens.get("expires_at")
            if (
                rejected_access_token is None
                and self._tokens.get("access_token")
                and expires_at is not None
                and float(expires_at) > datetime.now(UTC).timestamp() + 60
            ):
                return self.tokens
            refresh_token = self._tokens.get("refresh_token")
            if not refresh_token:
                raise VolkswagenAuthError("No refresh token is available; reconnect")
            return await self._token_request(
                {
                    "client_id": CLIENT_ID,
                    "redirect_uri": REDIRECT_URI,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                }
            )

    async def _token_request(self, form: dict[str, str]) -> dict[str, Any]:
        discovery = await self.discovery()
        endpoint = discovery.get("token_endpoint", f"{OIDC_BASE}token")
        try:
            async with self._session.post(
                endpoint,
                data=form,
                headers={"Accept": "application/json"},
            ) as response:
                payload = await self._json(response)
                self._raise_attestation(response, payload)
                if response.status >= 400:
                    error = payload.get("error") if isinstance(payload, dict) else None
                    description = (
                        payload.get("error_description")
                        if isinstance(payload, dict)
                        else None
                    )
                    safe_detail = "; ".join(
                        str(value)[:240] for value in (error, description) if value
                    )
                    detail = f": {safe_detail}" if safe_detail else ""
                    raise VolkswagenAuthError(
                        f"Volkswagen token exchange failed (HTTP {response.status}){detail}"
                    )
        except ClientError:
            raise VolkswagenNetworkError("Could not reach Volkswagen login") from None

        if not isinstance(payload, dict) or "access_token" not in payload:
            raise VolkswagenAuthError("Volkswagen returned no access token")
        merged = {**self._tokens, **payload}
        expires_in = payload.get("expires_in")
        expiry = (
            datetime.now(UTC).timestamp() + float(expires_in)
            if expires_in is not None
            else _jwt_exp(payload.get("access_token"))
            or _jwt_exp(payload.get("id_token"))
        )
        if expiry is not None:
            merged["expires_at"] = expiry
        self._tokens = merged
        await self._notify_tokens()
        return self.tokens

    async def _ensure_token(self) -> None:
        expires_at = self._tokens.get("expires_at")
        if (
            not self._tokens.get("access_token")
            or expires_at is not None
            and float(expires_at) <= datetime.now(UTC).timestamp() + 60
        ):
            await self.refresh()

    async def request(
        self,
        method: str,
        path: str,
        *,
        version: int = 1,
        json_data: Any = None,
        read: bool | None = None,
        retry_401: bool = True,
    ) -> Any:
        """Call a vehicle endpoint with safe, bounded retry behavior."""
        await self._ensure_token()
        delay = self._rate_limited_until - asyncio.get_running_loop().time()
        if delay > 0:
            await asyncio.sleep(delay)
        is_read = method.upper() == "GET" if read is None else read
        base = VEHICLE_V2 if version == 2 else VEHICLE_V1
        headers = {
            "Authorization": f"Bearer {self._tokens['access_token']}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Accept-Language": self._language,
            "User-Agent": "HomeAssistant-VolkswagenConnect/6",
        }
        if is_read:
            headers["x-vw-enable-cache"] = "true"
            headers["x-vw-max-poll-rate"] = "30000"

        attempts = 3 if is_read else 1
        for attempt in range(attempts):
            try:
                async with self._session.request(
                    method, f"{base}{path.lstrip('/')}", headers=headers, json=json_data
                ) as response:
                    payload = await self._json(response)
                    self._raise_attestation(response, payload)
                    if response.status == 401 and retry_401:
                        await self.refresh(self._tokens.get("access_token"))
                        return await self.request(
                            method,
                            path,
                            version=version,
                            json_data=json_data,
                            read=is_read,
                            retry_401=False,
                        )
                    if response.status == 403:
                        if self._looks_like_spin(payload):
                            raise VolkswagenSpinError(
                                "Volkswagen rejected or requires the configured S-PIN"
                            )
                        raise VolkswagenAuthError(
                            "Volkswagen denied this operation; check account consent and vehicle role"
                        )
                    if response.status == 404:
                        raise VolkswagenUnsupportedError(
                            "This vehicle does not support the requested operation"
                        )
                    if response.status == 409:
                        raise VolkswagenInProgressError(
                            "A Volkswagen request is already in progress"
                        )
                    if response.status == 429:
                        retry_after = self._retry_after(response)
                        self._rate_limited_until = (
                            asyncio.get_running_loop().time() + retry_after
                        )
                        raise VolkswagenRateLimitError(retry_after)
                    if response.status >= 500 and is_read and attempt + 1 < attempts:
                        await asyncio.sleep(0.5 * 2**attempt)
                        continue
                    if response.status >= 400:
                        raise VolkswagenApiError(
                            f"Volkswagen API request failed (HTTP {response.status})",
                            status=response.status,
                        )
                    return decode_envelope(payload)
            except (VolkswagenError, asyncio.CancelledError):
                raise
            except ClientError:
                if is_read and attempt + 1 < attempts:
                    await asyncio.sleep(0.5 * 2**attempt)
                    continue
                raise VolkswagenNetworkError(
                    "Could not reach the Volkswagen service"
                ) from None
        raise VolkswagenNetworkError("Could not reach the Volkswagen service")

    async def garage(self) -> list[dict[str, Any]]:
        """Return garage vehicles."""
        payload = await self.request("GET", "vehicles")
        return payload if isinstance(payload, list) else []

    async def capabilities(self, vin: str) -> dict[str, Any]:
        """Return capabilities for one vehicle."""
        payload = await self.request("GET", f"vehicles/{vin}/capabilities")
        return payload if isinstance(payload, dict) else {}

    async def status(self, vin: str) -> dict[str, Any]:
        """Return selective status with fallback to the generic status endpoint."""
        try:
            payload = await self.request(
                "GET", f"vehicles/{vin}/selectivestatus?jobs=all"
            )
        except VolkswagenUnsupportedError:
            payload = await self.request("GET", f"vehicles/{vin}/status")
        return payload if isinstance(payload, dict) else {}

    async def parking_position(self, vin: str) -> dict[str, Any] | None:
        """Return parking position when supported."""
        try:
            payload = await self.request("GET", f"vehicles/{vin}/parkingposition")
        except VolkswagenUnsupportedError:
            return None
        return payload if isinstance(payload, dict) else None

    async def command(
        self, vin: str, path: str, *, method: str = "POST", data: Any = None
    ) -> str | None:
        """Submit a write once and return its asynchronous request identifier."""
        payload = await self.request(
            method,
            f"vehicles/{vin}/{path}",
            json_data={} if data is None else data,
            read=False,
        )
        if isinstance(payload, dict):
            return (
                payload.get("requestID")
                or payload.get("requestId")
                or payload.get("id")
            )
        return None

    @staticmethod
    async def _json(response: ClientResponse) -> Any:
        if response.status == 204:
            return {}
        try:
            return await response.json(content_type=None)
        except (ValueError, json.JSONDecodeError):
            return {}

    @staticmethod
    def _raise_attestation(response: ClientResponse, payload: Any) -> None:
        assertion = response.headers.get("x-assertion-error")
        if assertion or (
            isinstance(payload, dict) and "attest" in json.dumps(payload).lower()
        ):
            raise VolkswagenAttestationError(
                "Volkswagen requires app attestation for this account/request. "
                "Home Assistant cannot emulate Android Play Integrity; use the official app "
                "or ask Volkswagen to permit the documented non-attested OAuth client flow."
            )

    @staticmethod
    def _looks_like_spin(payload: Any) -> bool:
        return isinstance(payload, dict) and "spin" in json.dumps(payload).lower()

    @staticmethod
    def _retry_after(response: ClientResponse) -> float:
        try:
            return max(0.0, float(response.headers.get("Retry-After", "30")))
        except ValueError:
            return 30.0

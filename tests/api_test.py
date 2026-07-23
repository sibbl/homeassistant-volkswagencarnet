"""Tests for OAuth and low-level CARIAD BFF behavior."""

from __future__ import annotations

import base64
import json
import logging
from urllib.parse import parse_qs, urlparse

import pytest

from custom_components.volkswagencarnet.api import (
    CLIENT_ID,
    REDIRECT_URI,
    CariadBffClient,
    VolkswagenAttestationError,
    VolkswagenAuthError,
    decode_envelope,
)


class FakeResponse:
    """Minimal aiohttp response context manager."""

    def __init__(self, status, payload, headers=None):
        self.status = status
        self.payload = payload
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def json(self, **_):
        return self.payload


class FakeSession:
    """Record requests and return queued responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def _response(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        return self._response("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self._response("POST", url, **kwargs)

    def request(self, method, url, **kwargs):
        return self._response(method, url, **kwargs)


def _jwt(exp):
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode()
    return f"x.{payload.rstrip('=')}.x"


@pytest.mark.asyncio
async def test_oauth_url_code_and_token_exchange():
    session = FakeSession(
        [
            FakeResponse(
                200,
                {
                    "authorization_endpoint": "https://login.example/authorize",
                    "token_endpoint": "https://login.example/token",
                },
            ),
            FakeResponse(
                200,
                {
                    "access_token": _jwt(2_000_000_000),
                    "refresh_token": "refresh-value",
                    "id_token": _jwt(2_000_000_000),
                },
            ),
        ]
    )
    client = CariadBffClient(session)
    oauth = await client.create_authorization()
    query = parse_qs(urlparse(oauth.authorization_url).query)
    assert query["client_id"] == [CLIENT_ID]
    assert query["redirect_uri"] == [REDIRECT_URI]
    assert query["response_type"] == ["code"]
    assert "code_challenge" not in query
    code = client.authorization_code(
        f"weconnect://authenticated?code=auth-code&state={oauth.state}",
        oauth.state,
    )
    tokens = await client.exchange_code(code)
    assert tokens["refresh_token"] == "refresh-value"
    assert tokens["expires_at"] == 2_000_000_000
    form = session.calls[-1][2]["data"]
    assert form == {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "code": "auth-code",
        "grant_type": "authorization_code",
    }


def test_identitykit_jwt_callback_extracts_inner_code():
    payload = (
        base64.urlsafe_b64encode(
            json.dumps(
                {"jtt": "authorization_code", "code": "inner-auth-code"}
            ).encode()
        )
        .decode()
        .rstrip("=")
    )
    wrapped = f"header.{payload}.signature"
    assert (
        CariadBffClient.authorization_code(
            f"weconnect://authenticated?code={wrapped}&state=expected", "expected"
        )
        == "inner-auth-code"
    )


def test_oauth_state_is_validated():
    with pytest.raises(VolkswagenAuthError):
        CariadBffClient.authorization_code(
            "weconnect://authenticated?code=secret&state=wrong", "expected"
        )


@pytest.mark.asyncio
async def test_refresh_and_single_401_retry():
    session = FakeSession(
        [
            FakeResponse(401, {}),
            FakeResponse(
                200,
                {
                    "token_endpoint": "https://login.example/token",
                    "authorization_endpoint": "https://login.example/auth",
                },
            ),
            FakeResponse(
                200,
                {
                    "access_token": "new-access",
                    "refresh_token": "new-refresh",
                    "expires_in": 3600,
                },
            ),
            FakeResponse(200, {"data": [{"vin": "TESTVIN"}], "error": None}),
        ]
    )
    client = CariadBffClient(
        session,
        tokens={"access_token": "old-access", "refresh_token": "old-refresh"},
    )
    result = await client.garage()
    assert result == [{"vin": "TESTVIN"}]
    vehicle_calls = [call for call in session.calls if "/vehicle/" in call[1]]
    assert len(vehicle_calls) == 2
    assert vehicle_calls[1][2]["headers"]["Authorization"] == "Bearer new-access"
    refresh_form = next(
        call[2]["data"]
        for call in session.calls
        if call[0] == "POST" and call[1] == "https://login.example/token"
    )
    assert refresh_form == {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "refresh_token": "old-refresh",
        "grant_type": "refresh_token",
    }


def test_envelope_and_direct_decoding():
    direct = {"charging": {"batteryStatus": {"currentSOC_pct": 73}}}
    assert decode_envelope(direct) is direct
    assert decode_envelope({"data": direct, "error": None}) is direct


@pytest.mark.asyncio
async def test_attestation_error_and_no_secret_logging(caplog):
    secret = "access-token-that-must-not-appear"
    session = FakeSession(
        [FakeResponse(403, {}, {"x-assertion-error": "integrity required"})]
    )
    client = CariadBffClient(
        session,
        tokens={"access_token": secret, "refresh_token": "also-secret"},
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(VolkswagenAttestationError):
        await client.garage()
    assert secret not in caplog.text
    assert "also-secret" not in caplog.text

"""Tests for selective-status normalization and old dashboard behavior."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from custom_components.volkswagencarnet.api import decode_envelope
from custom_components.volkswagencarnet.vehicle import Vehicle

FIXTURES = Path(__file__).parent / "fixtures"


def _payload(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "fixture",
    ["selective_status_direct.json", "selective_status_enveloped.json"],
)
def test_selective_status_legacy_entity_compatibility(fixture):
    client = AsyncMock()
    vehicle = Vehicle(
        client,
        {
            "vin": "WVWTEST0000000001",
            "nickname": "Fixture car",
            "model": {"name": "ID. Test", "year": 2026},
        },
    )
    vehicle._status = decode_envelope(_payload(fixture))
    instruments = {instrument.attr: instrument for instrument in vehicle.dashboard().instruments}
    assert instruments["battery_level"].state == 73
    assert instruments["electric_range"].state == 284
    assert instruments["charging"].state is True
    assert instruments["electric_climatisation"].target_temperature == 21.5
    assert instruments["climatisation_without_external_power"].state is True
    assert instruments["battery_level"].slug_attr == "battery_level"
    assert instruments["battery_level"].component == "sensor"


def test_unsupported_fields_do_not_create_spurious_entities():
    vehicle = Vehicle(AsyncMock(), {"vin": "WVWTEST0000000001"})
    vehicle._status = {"charging": {"batteryStatus": {"currentSOC_pct": 50}}}
    attrs = {item.attr for item in vehicle.dashboard().instruments}
    assert "battery_level" in attrs
    assert "fuel_level" not in attrs
    assert "scan_interval" in attrs


@pytest.mark.asyncio
async def test_command_request_id_is_pending_not_completed():
    client = AsyncMock()
    client.command.return_value = "request-123"
    vehicle = Vehicle(client, {"vin": "WVWTEST0000000001"})
    assert await vehicle.set_charger("start") is True
    assert vehicle._requests["charging"]["id"] == "request-123"
    assert vehicle._requests["charging"]["status"] == "pending"

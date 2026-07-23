from unittest.mock import patch, MagicMock

from homeassistant import config_entries
from homeassistant.const import (
    CONF_PASSWORD,
    CONF_USERNAME,
    CONF_RESOURCES,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult, FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry
from custom_components.volkswagencarnet import (
    VolkswagenCoordinator,
    async_migrate_entry,
    config_flow,
)
from custom_components.volkswagencarnet.api import VolkswagenNetworkError
from custom_components.volkswagencarnet.const import (
    CONF_REGION,
    DOMAIN,
    CONF_CONVERT,
    CONF_AVAILABLE_RESOURCES,
    CONF_NO_CONVERSION,
    CONF_VEHICLE,
)
from custom_components.volkswagencarnet.vehicle import Vehicle

DUMMY_CONFIG = {
    CONF_USERNAME: "test@example.invalid",
    CONF_PASSWORD: "test-only-password",
    CONF_REGION: "XX",
    CONF_CONVERT: CONF_NO_CONVERSION,
}
DUMMY_OPTIONS = {
    CONF_CONVERT: CONF_NO_CONVERSION,
    CONF_REGION: "XY",
}


@patch("custom_components.volkswagencarnet.config_flow.CariadBffClient.create_authorization")
async def test_flow_user_init_auth_fails(create_authorization, hass: HomeAssistant):
    """Test discovery errors return to the initial form."""
    create_authorization.side_effect = VolkswagenNetworkError("offline")
    _result: FlowResult = await hass.config_entries.flow.async_init(
        config_flow.DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        _result["flow_id"],
        user_input=DUMMY_CONFIG,
    )
    assert "user" == result["step_id"]
    assert result["errors"]["base"] == "cannot_connect"


@patch("custom_components.volkswagencarnet.config_flow.get_coordinator")
@patch("custom_components.volkswagencarnet.config_flow.get_vehicle")
async def test_options_flow(
    get_vehicle: MagicMock,
    get_coordinator: MagicMock,
    hass: HomeAssistant,
    m_connection,
):
    """Test options flow."""
    vehicle: Vehicle = MagicMock(spec=Vehicle)
    instrument = MagicMock()
    instrument.attr = "position"
    instrument.name = "Position"
    vehicle.dashboard.return_value.instruments = [instrument]
    vehicle.is_connection_state_is_online_supported = True
    vehicle.connection_state_is_online = True

    m_coordinator = MagicMock(VolkswagenCoordinator)

    get_vehicle.return_value = vehicle
    get_coordinator.return_value = m_coordinator

    # Create a new MockConfigEntry and add to HASS (bypassing config flow)
    entry = MockConfigEntry(
        domain=DOMAIN,
        # data={**DUMMY_CONFIG, **{"coordinator": m_coordinator}},
        data=DUMMY_CONFIG,
        options={"resources": {}, "unknown_stuff": "foobar"},
        entry_id="test",
    )
    entry.add_to_hass(hass)

    # Initialize options flow
    result = await hass.config_entries.options.async_init(entry.entry_id)

    # Verify that the first options step is a user form
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"

    # Enter the same dummy data just to get the next step
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input=DUMMY_OPTIONS,
    )

    # Verify that the options step is a instrument selection form
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "select_instruments"
    assert result["last_step"] is True

    new_resources = ["position"]
    # Select some instruments
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={CONF_RESOURCES: new_resources}
    )

    # Verify that the flow finishes
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["title"] == ""

    # Verify that the options were updated
    assert entry.options.get(CONF_RESOURCES) == new_resources
    # but nothing unknown was destroyed
    assert entry.options.get("unknown_stuff") == "foobar"
    # and we have something in "all resources"
    assert entry.options.get(CONF_AVAILABLE_RESOURCES, None) is not None


async def test_version_three_entry_migrates_to_oauth_reauth(hass: HomeAssistant):
    """Old credentials are removed without losing vehicle/options compatibility."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        data={
            **DUMMY_CONFIG,
            CONF_VEHICLE: "WVWTEST0000000001",
            "name": "Fixture car",
        },
        options={
            CONF_RESOURCES: ["battery_level"],
            CONF_AVAILABLE_RESOURCES: {"battery_level": "Battery level"},
        },
    )
    entry.add_to_hass(hass)
    assert await async_migrate_entry(hass, entry)
    assert entry.version == 4
    assert CONF_PASSWORD not in entry.data
    assert entry.data[CONF_VEHICLE] == "WVWTEST0000000001"
    assert entry.options[CONF_RESOURCES] == ["battery_level"]

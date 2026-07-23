"""Config flow for Volkswagen Connect using the CARIAD BFF OAuth client."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_NAME,
    CONF_PASSWORD,
    CONF_RESOURCES,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.entity_registry import async_get

from .api import (
    CariadBffClient,
    OAuthState,
    VolkswagenAttestationError,
    VolkswagenAuthError,
    VolkswagenError,
)
from .const import (
    CONF_AVAILABLE_RESOURCES,
    CONF_CALLBACK_URL,
    CONF_CONVERT,
    CONF_MUTABLE,
    CONF_NO_CONVERSION,
    CONF_REGION,
    CONF_SPIN,
    CONF_TOKENS,
    CONF_VEHICLE,
    CONVERT_DICT,
    DEFAULT_REGION,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
)
from .util import get_coordinator, get_vehicle
from .vehicle import Connection, Vehicle

_LOGGER = logging.getLogger(__name__)

# Username/password remain visible for familiar UX and password-manager
# compatibility, but the BFF never receives them. Authentication happens in
# Volkswagen's browser UI and neither value is stored in new entries.
DATA_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_NAME, default=""): str,
        vol.Optional(CONF_USERNAME, default=""): str,
        vol.Optional(CONF_PASSWORD, default=""): str,
        vol.Optional(CONF_SPIN, default=""): str,
        vol.Optional(CONF_REGION, default=DEFAULT_REGION): str,
        vol.Optional(CONF_MUTABLE, default=True): cv.boolean,
        vol.Optional(CONF_CONVERT, default=CONF_NO_CONVERSION): vol.In(CONVERT_DICT),
        vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_UPDATE_INTERVAL): cv.positive_int,
    }
)


class VolkswagenCarnetConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure Volkswagen Connect."""

    VERSION = 4

    def __init__(self) -> None:
        self._entry: ConfigEntry | None = None
        self._init_info: dict = {}
        self._errors: dict[str, str] = {}
        self._oauth: OAuthState | None = None
        self._client: CariadBffClient | None = None
        self._connection: Connection | None = None

    async def async_step_user(self, user_input: dict | None = None) -> FlowResult:
        """Collect integration settings before browser authorization."""
        if user_input is None:
            return self.async_show_form(step_id="user", data_schema=DATA_SCHEMA, errors=self._errors)

        self._errors = {}
        self._init_info = dict(user_input)
        # The browser receives account credentials directly. Do not persist a
        # redundant password or pass credentials through integration code.
        self._init_info.pop(CONF_PASSWORD, None)
        if not self._init_info.get(CONF_USERNAME):
            self._init_info.pop(CONF_USERNAME, None)
        self._client = CariadBffClient(
            async_get_clientsession(self.hass),
            language=getattr(self.hass.config, "language", None) or "de-DE",
        )
        try:
            self._oauth = await self._client.create_authorization()
        except VolkswagenError:
            self._errors["base"] = "cannot_connect"
            return self.async_show_form(step_id="user", data_schema=DATA_SCHEMA, errors=self._errors)
        return await self.async_step_authorize()

    async def async_step_authorize(self, user_input: dict | None = None) -> FlowResult:
        """Accept the custom-scheme URL displayed by the browser/app handoff."""
        if self._oauth is None or self._client is None:
            return await self.async_step_user()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                code = self._client.authorization_code(user_input[CONF_CALLBACK_URL], self._oauth.state)
                tokens = await self._client.exchange_code(code)
                self._init_info[CONF_TOKENS] = tokens
                self._connection = Connection(
                    async_get_clientsession(self.hass),
                    tokens=tokens,
                    language=getattr(self.hass.config, "language", None) or "de-DE",
                    spin=self._init_info.get(CONF_SPIN, ""),
                )
                await self._connection.update()
            except VolkswagenAttestationError as err:
                _LOGGER.warning("Volkswagen authorization requires attestation: %s", err)
                errors["base"] = "attestation_required"
            except VolkswagenAuthError as err:
                _LOGGER.warning("Volkswagen authorization failed: %s", err)
                errors["base"] = "invalid_auth"
            except VolkswagenError as err:
                _LOGGER.warning("Volkswagen connection failed during authorization: %s", err)
                errors["base"] = "cannot_connect"
            else:
                self._init_info["CONF_VEHICLES"] = {
                    vehicle.vin: vehicle.dashboard().instruments for vehicle in self._connection.vehicles
                }
                return await self.async_step_select_vehicle()

        return self.async_show_form(
            step_id="authorize",
            data_schema=vol.Schema({vol.Required(CONF_CALLBACK_URL): str}),
            errors=errors,
            description_placeholders={"authorization_url": self._oauth.authorization_url},
        )

    async def async_step_select_vehicle(self, user_input: dict | None = None) -> FlowResult:
        """Select one garage vehicle."""
        if user_input is not None:
            self._init_info[CONF_VEHICLE] = user_input[CONF_VEHICLE]
            return await self.async_step_select_instruments()
        vehicles = self._init_info.get("CONF_VEHICLES")
        if not vehicles:
            return self.async_abort(reason="no_vehicles")
        return self.async_show_form(
            step_id="select_vehicle",
            data_schema=vol.Schema({vol.Required(CONF_VEHICLE): vol.In(vehicles.keys())}),
        )

    async def async_step_select_instruments(self, user_input: dict | None = None) -> FlowResult:
        """Preserve the established instrument-selection UX."""
        instruments = self._init_info["CONF_VEHICLES"][self._init_info[CONF_VEHICLE]]
        instruments_dict = {instrument.attr: instrument.name for instrument in instruments}
        if user_input is not None:
            self._init_info.pop("CONF_VEHICLES", None)
            if not self._init_info.get(CONF_NAME):
                self._init_info[CONF_NAME] = self._init_info[CONF_VEHICLE]
            await self.async_set_unique_id(self._init_info[CONF_VEHICLE])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=self._init_info[CONF_NAME],
                data=self._init_info,
                options={
                    CONF_RESOURCES: user_input[CONF_RESOURCES],
                    CONF_AVAILABLE_RESOURCES: instruments_dict,
                },
            )
        return self.async_show_form(
            step_id="select_instruments",
            data_schema=vol.Schema(
                {vol.Optional(CONF_RESOURCES, default=list(instruments_dict)): cv.multi_select(instruments_dict)}
            ),
            last_step=True,
        )

    async def async_step_reauth(self, user_input: dict | None = None) -> FlowResult:
        """Start OAuth again for an existing entry."""
        self._entry = self.hass.config_entries.async_get_entry(self.context.get("entry_id"))
        self._client = CariadBffClient(
            async_get_clientsession(self.hass),
            language=getattr(self.hass.config, "language", None) or "de-DE",
        )
        try:
            self._oauth = await self._client.create_authorization()
        except VolkswagenError:
            return self.async_abort(reason="cannot_connect")
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict | None = None) -> FlowResult:
        """Accept a fresh OAuth callback for the existing entry."""
        assert self._entry is not None and self._client is not None
        assert self._oauth is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                code = self._client.authorization_code(user_input[CONF_CALLBACK_URL], self._oauth.state)
                tokens = await self._client.exchange_code(code)
            except VolkswagenAttestationError:
                errors["base"] = "attestation_required"
            except VolkswagenAuthError:
                errors["base"] = "invalid_auth"
            except VolkswagenError:
                errors["base"] = "cannot_connect"
            else:
                self.hass.config_entries.async_update_entry(
                    self._entry,
                    data={**self._entry.data, CONF_TOKENS: tokens},
                )
                await self.hass.config_entries.async_reload(self._entry.entry_id)
                return self.async_abort(reason="reauth_successful")
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_CALLBACK_URL): str}),
            errors=errors,
            description_placeholders={"authorization_url": self._oauth.authorization_url},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry):
        return VolkswagenCarnetOptionsFlowHandler(config_entry)


class VolkswagenCarnetOptionsFlowHandler(config_entries.OptionsFlow):
    """Keep existing options and entity selection behavior."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        super().__init__()
        self._config_entry = config_entry
        self._data: dict = {}

    async def async_step_init(self, user_input: dict | None = None) -> FlowResult:
        return await self.async_step_user()

    async def async_step_user(self, user_input: dict | None = None) -> FlowResult:
        if user_input is not None:
            self._data = user_input
            return await self.async_step_select_instruments()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SPIN,
                        default=self._config_entry.data.get(CONF_SPIN, ""),
                    ): str,
                    vol.Optional(
                        CONF_REGION,
                        default=self._config_entry.options.get(
                            CONF_REGION,
                            self._config_entry.data.get(CONF_REGION, DEFAULT_REGION),
                        ),
                    ): str,
                    vol.Optional(
                        CONF_MUTABLE,
                        default=self._config_entry.data.get(CONF_MUTABLE, True),
                    ): cv.boolean,
                    vol.Optional(
                        CONF_CONVERT,
                        default=self._config_entry.data.get(CONF_CONVERT, CONF_NO_CONVERSION),
                    ): vol.In(CONVERT_DICT),
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=self._config_entry.options.get(
                            CONF_SCAN_INTERVAL,
                            self._config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_UPDATE_INTERVAL),
                        ),
                    ): cv.positive_int,
                }
            ),
        )

    async def async_step_select_instruments(self, user_input: dict | None = None) -> FlowResult:
        coordinator = await get_coordinator(self.hass, self._config_entry)
        data = self._config_entry.as_dict()
        vehicle: Vehicle = get_vehicle(coordinator=coordinator)
        current = {instrument.attr: instrument.name for instrument in vehicle.dashboard().instruments}
        previously_available = data.get("options", {}).get(CONF_AVAILABLE_RESOURCES, {})
        instruments = {**previously_available, **current}

        if user_input is not None:
            old_resources = set(data.get("options", {}).get(CONF_RESOURCES, []))
            new_resources = set(user_input[CONF_RESOURCES])
            old_convert = data.get("data", {}).get(CONF_CONVERT, CONF_NO_CONVERSION)
            if old_resources - new_resources or old_convert != self._data.get(CONF_CONVERT, CONF_NO_CONVERSION):
                async_get(self.hass).async_clear_config_entry(self._config_entry.entry_id)
            data["data"].update(self._data)
            self.hass.config_entries.async_update_entry(self._config_entry, data=data["data"])
            return self.async_create_entry(
                title="",
                data={
                    **data.get("options", {}),
                    CONF_RESOURCES: user_input[CONF_RESOURCES],
                    CONF_AVAILABLE_RESOURCES: instruments,
                },
            )

        selected = [attr for attr in instruments if attr in data.get("options", {}).get(CONF_RESOURCES, [])]
        return self.async_show_form(
            step_id="select_instruments",
            data_schema=vol.Schema({vol.Optional(CONF_RESOURCES, default=selected): cv.multi_select(instruments)}),
            last_step=True,
        )

"""Legacy-compatible vehicle and dashboard adapter for the CARIAD BFF."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
import re
from typing import Any, Callable

from .api import CariadBffClient, VolkswagenUnsupportedError

Getter = Callable[["Vehicle"], Any]


def _path(data: Any, *parts: str, default: Any = None) -> Any:
    """Read a case-sensitive nested field."""
    value = data
    for part in parts:
        if not isinstance(value, dict) or part not in value:
            return default
        value = value[part]
    return value


def _first(data: Any, paths: tuple[tuple[str, ...], ...], default: Any = None) -> Any:
    for parts in paths:
        value = _path(data, *parts)
        if value is not None:
            return value
    return default


def _section(root: dict[str, Any], name: str) -> dict[str, Any]:
    """Unwrap the optional section-level data/value containers."""
    value = root.get(name, {})
    if isinstance(value, dict) and isinstance(value.get("data"), dict):
        value = value["data"]
    return value if isinstance(value, dict) else {}


def _snake(value: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", value).lower()


@dataclass(frozen=True, slots=True)
class InstrumentSpec:
    attr: str
    name: str
    component: str
    getter: Getter
    unit: str | None = None
    device_class: str | None = None
    state_class: str | None = None
    entity_type: str | None = None
    icon: str | None = None
    mutable: str | None = None
    options: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None


class Instrument:
    """Object exposing the established volkswagencarnet dashboard contract."""

    def __init__(self, vehicle: "Vehicle", spec: InstrumentSpec) -> None:
        self.vehicle = vehicle
        self._spec = spec
        self.callback: Callable[[], None] | None = None
        self._current_interval = vehicle.scan_interval

    @property
    def attr(self) -> str:
        return self._spec.attr

    @property
    def slug_attr(self) -> str:
        return self.attr

    @property
    def name(self) -> str:
        return self._spec.name

    @property
    def component(self) -> str:
        return self._spec.component

    @property
    def state(self) -> Any:
        if self.attr == "scan_interval":
            return self._current_interval
        return self._spec.getter(self.vehicle)

    @property
    def is_on(self) -> bool:
        return bool(self.state)

    @property
    def is_supported(self) -> bool:
        return self.attr == "scan_interval" or self.state is not None

    @property
    def is_locked(self) -> bool:
        return bool(self.state)

    @property
    def unit(self) -> str | None:
        return self._spec.unit

    @property
    def device_class(self) -> str | None:
        return self._spec.device_class

    @property
    def state_class(self) -> str | None:
        return self._spec.state_class

    @property
    def entity_type(self) -> str | None:
        return self._spec.entity_type

    @property
    def icon(self) -> str | None:
        return self._spec.icon

    @property
    def assumed_state(self) -> bool:
        return self._spec.mutable is not None

    @property
    def attributes(self) -> dict[str, Any]:
        return {}

    @property
    def last_refresh(self) -> datetime | None:
        return self.vehicle.last_refresh

    @property
    def options(self) -> tuple[str, ...]:
        return self._spec.options

    @property
    def current_option(self) -> str | None:
        value = self.state
        return str(value) if value is not None else None

    @property
    def min_value(self) -> float | None:
        return self._spec.minimum

    @property
    def max_value(self) -> float | None:
        return self._spec.maximum

    @property
    def native_step(self) -> float | None:
        return self._spec.step

    async def turn_on(self) -> None:
        await self._set(True)

    async def turn_off(self) -> None:
        await self._set(False)

    async def lock(self) -> None:
        await self.vehicle.set_lock("lock", self.vehicle.spin)

    async def unlock(self) -> None:
        await self.vehicle.set_lock("unlock", self.vehicle.spin)

    async def set_value(self, value: Any) -> None:
        await self._set(value)

    async def _set(self, value: Any) -> None:
        operation = self._spec.mutable
        if operation == "charging":
            await self.vehicle.set_charger("start" if value else "stop")
        elif operation == "window_heater":
            await self.vehicle.set_window_heating("start" if value else "stop")
        elif operation == "climate_without_power":
            await self.vehicle.set_climatisation_settings("climatisation_without_external_power", value)
        elif operation == "target_soc":
            await self.vehicle.set_charging_settings("battery_target_charge_level", value)
        elif operation == "max_ac":
            await self.vehicle.set_charging_settings("max_charge_amperage", value)
        elif operation == "reduced_ac":
            await self.vehicle.set_charging_settings("reduced_ac_charging", value)
        elif operation == "battery_care":
            await self.vehicle.set_charging_care_settings(value)
        elif operation == "request_update" and value:
            await self.vehicle.set_refresh()
        elif operation == "combustion_heating":
            await self.vehicle.set_auxiliary_climatisation("start" if value else "stop", self.vehicle.spin)
        else:
            raise VolkswagenUnsupportedError(f"{self.attr} is read-only")
        if self.callback:
            self.callback()


class BinarySensor(Instrument):
    """Compatibility type."""


class Sensor(Instrument):
    """Compatibility type."""


class Switch(Instrument):
    """Compatibility type."""


class Select(Instrument):
    """Compatibility type."""


class Number(Instrument):
    """Compatibility type."""


class Position(Instrument):
    """Compatibility type."""


class DoorLock(Instrument):
    """Compatibility type."""


class TrunkLock(Instrument):
    """Compatibility type."""


class Climate(Instrument):
    """Climate compatibility instrument."""

    @property
    def target_temperature(self) -> Any:
        return self.vehicle.climatisation_target_temperature

    @property
    def current_temperature(self) -> Any:
        return self.vehicle.outside_temperature

    @property
    def hvac_mode(self) -> bool:
        return bool(self.state)

    async def set_temperature(self, temperature: float) -> None:
        await self.vehicle.set_climatisation_settings("climatisation_target_temperature", temperature)

    async def set_hvac_mode(self, enabled: bool) -> None:
        if self.attr == "combustion_climatisation":
            await self.vehicle.set_auxiliary_climatisation("start" if enabled else "stop", self.vehicle.spin)
        else:
            await self.vehicle.set_climatisation("start" if enabled else "stop")


def _charging(vehicle: "Vehicle", *parts: str) -> Any:
    return _path(vehicle.sections["charging"], *parts)


def _climate(vehicle: "Vehicle", *parts: str) -> Any:
    return _path(vehicle.sections["climatisation"], *parts)


def _fuel(vehicle: "Vehicle", *parts: str) -> Any:
    return _path(vehicle.sections["fuelStatus"], *parts)


def _measure(vehicle: "Vehicle", *parts: str) -> Any:
    return _path(vehicle.sections["measurements"], *parts)


def _access_states(vehicle: "Vehicle") -> list[dict[str, Any]]:
    access = vehicle.sections["access"]
    for key in ("accessStatus", "doors", "doorStatus", "overallStatus"):
        value = access.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            return [
                {"name": name, **item} if isinstance(item, dict) else {"name": name, "status": item}
                for name, item in value.items()
            ]
    return []


def _access_group(vehicle: "Vehicle", kind: str) -> list[dict[str, Any]]:
    """Return access entries from common grouped and flat BFF layouts."""
    access = vehicle.sections["access"]
    containers = [
        access,
        _path(access, "accessStatus", default={}),
        _path(access, "accessStatus", "status", default={}),
    ]
    aliases = {
        "door": ("doors", "doorStatus"),
        "window": ("windows", "windowStatus"),
        "trunk": ("trunk", "trunkStatus", "lids"),
        "sunroof": ("sunroof", "sunRoof", "sunroofStatus"),
    }[kind]
    for container in containers:
        for key in aliases:
            value = container.get(key) if isinstance(container, dict) else None
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
            if isinstance(value, dict):
                return [
                    {"name": name, **item} if isinstance(item, dict) else {"name": name, "status": item}
                    for name, item in value.items()
                ]
    return [item for item in _access_states(vehicle) if kind in str(item.get("name") or item.get("id") or "").lower()]


def _closed(vehicle: "Vehicle", kind: str) -> bool | None:
    matches = _access_group(vehicle, kind)
    if not matches:
        return None
    return all(
        str(item.get("status") or item.get("state") or "").lower() in {"closed", "locked", "safe"} for item in matches
    )


def _locked(vehicle: "Vehicle", trunk: bool = False) -> bool | None:
    wanted = "trunk" if trunk else "door"
    matches = _access_group(vehicle, wanted)
    if not matches:
        overall = _first(
            vehicle.sections["access"],
            (
                ("accessStatus", "overallStatus"),
                ("accessStatus", "doorLockStatus"),
                ("overallStatus",),
                ("doorLockStatus",),
                ("lockStatus",),
            ),
        )
        return str(overall).lower() in {"locked", "safe"} if overall is not None else None
    return all(
        str(item.get("lockStatus") or item.get("status") or "").lower() in {"locked", "safe"} for item in matches
    )


SPECS: tuple[InstrumentSpec, ...] = (
    InstrumentSpec("position", "Position", "device_tracker", lambda v: v.position, icon="mdi:car"),
    InstrumentSpec(
        "distance",
        "Odometer",
        "sensor",
        lambda v: _measure(v, "odometer_km"),
        "km",
        "distance",
        "total_increasing",
    ),
    InstrumentSpec(
        "battery_level",
        "Battery level",
        "sensor",
        lambda v: _charging(v, "batteryStatus", "currentSOC_pct"),
        "%",
        "battery",
        "measurement",
    ),
    InstrumentSpec(
        "electric_range",
        "Electric range",
        "sensor",
        lambda v: _charging(v, "batteryStatus", "cruisingRangeElectric_km"),
        "km",
        "distance",
        "measurement",
    ),
    InstrumentSpec(
        "combustion_range",
        "Combustion range",
        "sensor",
        lambda v: _fuel(v, "rangeLiquidFuel_km"),
        "km",
        "distance",
        "measurement",
    ),
    InstrumentSpec(
        "combined_range",
        "Combined range",
        "sensor",
        lambda v: _fuel(v, "rangeTotal_km"),
        "km",
        "distance",
        "measurement",
    ),
    InstrumentSpec(
        "fuel_level",
        "Fuel level",
        "sensor",
        lambda v: _fuel(v, "currentFuelLevel_pct"),
        "%",
        None,
        "measurement",
    ),
    InstrumentSpec(
        "adblue_level",
        "AdBlue range",
        "sensor",
        lambda v: _fuel(v, "rangeAdBlue_km"),
        "km",
        "distance",
        "measurement",
    ),
    InstrumentSpec(
        "charging_time_left",
        "Charging time left",
        "sensor",
        lambda v: _charging(v, "chargingStatus", "remainingChargingTimeToComplete_min"),
        "min",
        "duration",
        "measurement",
    ),
    InstrumentSpec(
        "charge_power",
        "Charge power",
        "sensor",
        lambda v: _charging(v, "chargingStatus", "chargePower_kW"),
        "kW",
        "power",
        "measurement",
    ),
    InstrumentSpec(
        "charge_rate",
        "Charge rate",
        "sensor",
        lambda v: _charging(v, "chargingStatus", "chargeRate_kmph"),
        "km/h",
        "speed",
        "measurement",
    ),
    InstrumentSpec(
        "charging_state",
        "Charging state",
        "sensor",
        lambda v: _charging(v, "chargingStatus", "chargingState"),
    ),
    InstrumentSpec(
        "plug_connection_state",
        "Plug connection state",
        "sensor",
        lambda v: _charging(v, "plugStatus", "plugConnectionState"),
    ),
    InstrumentSpec(
        "plug_lock_state",
        "Plug lock state",
        "sensor",
        lambda v: _charging(v, "plugStatus", "plugLockState"),
    ),
    InstrumentSpec(
        "external_power",
        "External power",
        "binary_sensor",
        lambda v: (
            str(_charging(v, "plugStatus", "externalPower")).lower() in {"active", "available", "true", "on"}
            if _charging(v, "plugStatus", "externalPower") is not None
            else None
        ),
        device_class="plug",
    ),
    InstrumentSpec(
        "charging",
        "Charging",
        "switch",
        lambda v: v.charging,
        icon="mdi:ev-station",
        mutable="charging",
    ),
    InstrumentSpec(
        "battery_target_charge_level",
        "Target charge level",
        "number",
        lambda v: _charging(v, "chargingSettings", "targetSOC_pct"),
        "%",
        "battery",
        entity_type="config",
        mutable="target_soc",
        minimum=50,
        maximum=100,
        step=10,
    ),
    InstrumentSpec(
        "charge_max_ampere",
        "Maximum charge current",
        "number",
        lambda v: _charging(v, "chargingSettings", "maxChargeCurrentAC_A"),
        "A",
        "current",
        entity_type="config",
        mutable="max_ac",
        minimum=5,
        maximum=32,
        step=1,
    ),
    InstrumentSpec(
        "charge_max_ac",
        "AC charge current",
        "select",
        lambda v: _charging(v, "chargingSettings", "maxChargeCurrentAC"),
        entity_type="config",
        mutable="reduced_ac",
        options=("reduced", "maximum"),
    ),
    InstrumentSpec(
        "battery_care_mode",
        "Battery care mode",
        "select",
        lambda v: _path(
            v.sections["batteryChargingCare"],
            "chargingCareSettings",
            "batteryCareMode",
        ),
        entity_type="config",
        mutable="battery_care",
        options=("activated", "deactivated"),
    ),
    InstrumentSpec(
        "electric_climatisation",
        "Electric climatisation",
        "climate",
        lambda v: v.electric_climatisation,
        icon="mdi:hvac",
        mutable="electric_climate",
    ),
    InstrumentSpec(
        "combustion_climatisation",
        "Combustion climatisation",
        "climate",
        lambda v: v.auxiliary_climatisation,
        icon="mdi:radiator",
        mutable="aux_climate",
    ),
    InstrumentSpec(
        "window_heater",
        "Window heater",
        "switch",
        lambda v: v.window_heater,
        icon="mdi:car-defrost-rear",
        mutable="window_heater",
    ),
    InstrumentSpec(
        "climatisation_without_external_power",
        "Climatisation without external power",
        "switch",
        lambda v: v.climatisation_without_external_power,
        entity_type="config",
        mutable="climate_without_power",
    ),
    InstrumentSpec(
        "climatisation_target_temperature",
        "Climatisation target temperature",
        "sensor",
        lambda v: v.climatisation_target_temperature,
        "°C",
        "temperature",
        "measurement",
    ),
    InstrumentSpec(
        "outside_temperature",
        "Outside temperature",
        "sensor",
        lambda v: v.outside_temperature,
        "°C",
        "temperature",
        "measurement",
    ),
    InstrumentSpec(
        "door_locked",
        "Doors locked",
        "lock",
        lambda v: _locked(v),
        icon="mdi:car-door-lock",
        mutable="lock",
    ),
    InstrumentSpec(
        "trunk_locked",
        "Trunk locked",
        "lock",
        lambda v: _locked(v, True),
        icon="mdi:car-back",
        mutable="lock",
    ),
    InstrumentSpec(
        "doors_closed",
        "Doors closed",
        "binary_sensor",
        lambda v: _closed(v, "door"),
        device_class="door",
    ),
    InstrumentSpec(
        "windows_closed",
        "Windows closed",
        "binary_sensor",
        lambda v: _closed(v, "window"),
        device_class="window",
    ),
    InstrumentSpec(
        "sunroof_closed",
        "Sunroof closed",
        "binary_sensor",
        lambda v: _closed(v, "sunroof"),
        device_class="window",
    ),
    InstrumentSpec(
        "parking_light",
        "Parking light",
        "binary_sensor",
        lambda v: (_path(v.sections["vehicleLights"], "lightsStatus", "parkingLight") in (True, "on", "active")),
        device_class="light",
    ),
    InstrumentSpec(
        "last_connected",
        "Last connected",
        "sensor",
        lambda v: v.last_connected,
        device_class="timestamp",
        entity_type="diag",
    ),
    InstrumentSpec(
        "request_in_progress",
        "Request in progress",
        "binary_sensor",
        lambda v: v.request_in_progress,
        entity_type="diag",
        icon="mdi:update",
    ),
    InstrumentSpec(
        "service_inspection",
        "Service inspection",
        "sensor",
        lambda v: _path(
            v.sections["vehicleHealthInspection"],
            "inspectionStatus",
            "daysUntilInspection",
        ),
        "d",
        "duration",
    ),
    InstrumentSpec(
        "oil_inspection",
        "Oil inspection",
        "sensor",
        lambda v: _path(v.sections["oilLevel"], "oilLevelStatus"),
    ),
    InstrumentSpec(
        "scan_interval",
        "Scan interval",
        "number",
        lambda v: v.scan_interval,
        "min",
        None,
        entity_type="config",
        minimum=0,
        maximum=60,
        step=1,
    ),
    # These established attributes came from services which are not present in
    # the documented BFF selective-status contract. They remain in the catalog
    # when an upgraded entry selected them, so HA keeps the same entity/unique
    # ID and reports it unavailable instead of deleting it.
    InstrumentSpec(
        "request_update",
        "Request update",
        "switch",
        lambda v: False,
        icon="mdi:update",
        mutable="request_update",
    ),
    InstrumentSpec(
        "combustion_engine_heating",
        "Combustion engine heating",
        "switch",
        lambda v: v.auxiliary_climatisation,
        icon="mdi:radiator",
        mutable="combustion_heating",
    ),
    InstrumentSpec(
        "trip_last_average_speed",
        "Last trip average speed",
        "sensor",
        lambda v: None,
        "km/h",
        "speed",
    ),
    InstrumentSpec(
        "trip_last_average_electric_consumption",
        "Last trip average electric consumption",
        "sensor",
        lambda v: None,
        "kWh/100 km",
    ),
    InstrumentSpec(
        "trip_last_average_fuel_consumption",
        "Last trip average fuel consumption",
        "sensor",
        lambda v: None,
        "L/100 km",
    ),
    InstrumentSpec(
        "trip_last_duration",
        "Last trip duration",
        "sensor",
        lambda v: None,
        "min",
        "duration",
    ),
    InstrumentSpec(
        "trip_last_length",
        "Last trip length",
        "sensor",
        lambda v: None,
        "km",
        "distance",
    ),
    InstrumentSpec(
        "trip_refuel_average_speed",
        "Since refuel average speed",
        "sensor",
        lambda v: None,
        "km/h",
        "speed",
    ),
    InstrumentSpec(
        "trip_refuel_average_electric_consumption",
        "Since refuel average electric consumption",
        "sensor",
        lambda v: None,
        "kWh/100 km",
    ),
    InstrumentSpec(
        "trip_refuel_average_fuel_consumption",
        "Since refuel average fuel consumption",
        "sensor",
        lambda v: None,
        "L/100 km",
    ),
    InstrumentSpec(
        "trip_refuel_duration",
        "Since refuel duration",
        "sensor",
        lambda v: None,
        "min",
        "duration",
    ),
    InstrumentSpec(
        "trip_refuel_length",
        "Since refuel distance",
        "sensor",
        lambda v: None,
        "km",
        "distance",
    ),
)


class Dashboard:
    """Compatibility dashboard."""

    _TYPES = {
        "binary_sensor": BinarySensor,
        "sensor": Sensor,
        "switch": Switch,
        "select": Select,
        "number": Number,
        "device_tracker": Position,
        "lock": DoorLock,
        "climate": Climate,
    }

    def __init__(self, vehicle: "Vehicle", **config: Any) -> None:
        mutable = config.get("mutable", True) is not False
        include = set(config.get("include") or ())
        legacy_names = config.get("names") or {}
        instruments = []
        for original in SPECS:
            if original.mutable and not mutable and original.attr not in include:
                continue
            if original.attr not in include and original.attr != "scan_interval" and original.getter(vehicle) is None:
                continue
            spec = replace(original, name=legacy_names[original.attr]) if original.attr in legacy_names else original
            if original.unit in {"km", "km/h"} and (config.get("miles") or config.get("scandinavian_miles")):
                getter = original.getter
                divisor = 10 if config.get("scandinavian_miles") else 1 / 0.621371
                unit = "mil" if config.get("scandinavian_miles") else ("mph" if original.unit == "km/h" else "mi")
                spec = replace(
                    spec,
                    getter=lambda value, source=getter, factor=divisor: (
                        round(float(source(value)) / factor, 1) if source(value) is not None else None
                    ),
                    unit=unit,
                )
            instruments.append(self._TYPES[spec.component](vehicle, spec))
        self.instruments = instruments


class Vehicle:
    """Normalize BFF payloads while retaining the old public vehicle methods."""

    def __init__(
        self,
        client: CariadBffClient,
        garage_data: dict[str, Any],
        *,
        spin: str = "",
    ) -> None:
        self._client = client
        self._garage = garage_data
        self._status: dict[str, Any] = {}
        self._capabilities: dict[str, Any] = {}
        self._capabilities_loaded = False
        self._parking: dict[str, Any] | None = None
        self._requests: dict[str, dict[str, Any]] = {}
        self.spin = spin
        self.last_refresh: datetime | None = None
        self.scan_interval = 5

    @property
    def vin(self) -> str:
        return str(self._garage.get("vin", ""))

    @property
    def model(self) -> str:
        model = self._garage.get("model")
        if isinstance(model, dict):
            return str(model.get("name") or model.get("modelName") or "Volkswagen")
        return str(model or self._garage.get("nickname") or "Volkswagen")

    @property
    def model_year(self) -> str:
        model = self._garage.get("model")
        value = model.get("year") if isinstance(model, dict) else None
        return str(value or self._garage.get("modelYear") or "")

    @property
    def model_image(self) -> str | None:
        images = self._garage.get("images", [])
        if isinstance(images, list):
            for image in images:
                if isinstance(image, dict) and image.get("url"):
                    return image["url"]
        return None

    @property
    def is_model_image_supported(self) -> bool:
        return self.model_image is not None

    @property
    def sections(self) -> dict[str, dict[str, Any]]:
        names = {
            "access",
            "batteryChargingCare",
            "batterySupport",
            "chargingProfiles",
            "climatisationTimers",
            "chargingTimers",
            "charging",
            "climatisation",
            "departureProfiles",
            "fuelStatus",
            "measurements",
            "oilLevel",
            "readiness",
            "userCapabilities",
            "vehicleHealthInspection",
            "vehicleHealthWarnings",
            "vehicleLights",
            "vehicleWakeUp",
            "honkAndFlash",
            "departureTimers",
        }
        return {name: _section(self._status, name) for name in names}

    async def update(self) -> None:
        self._status = await self._client.status(self.vin)
        if not self._capabilities_loaded:
            try:
                self._capabilities = await self._client.capabilities(self.vin)
            except VolkswagenUnsupportedError:
                self._capabilities = {}
            self._capabilities_loaded = True
        self._parking = await self._client.parking_position(self.vin)
        try:
            pending = await self._client.request("GET", f"vehicles/{self.vin}/pendingrequests")
            if isinstance(pending, dict):
                self._requests["pending"] = pending
            elif isinstance(pending, list):
                self._requests["pending"] = {"requests": pending}
        except VolkswagenUnsupportedError:
            pass
        self.last_refresh = datetime.now(UTC)

    def dashboard(self, **config: Any) -> Dashboard:
        self.spin = str(config.get("spin") or self.spin)
        return Dashboard(self, **config)

    @property
    def position(self) -> tuple[float, float] | None:
        if not self._parking:
            return None
        lat = _first(
            self._parking,
            (
                ("lat",),
                ("latitude",),
                ("position", "lat"),
                ("parkingPosition", "latitude"),
            ),
        )
        lon = _first(
            self._parking,
            (
                ("lon",),
                ("longitude",),
                ("position", "lon"),
                ("parkingPosition", "longitude"),
            ),
        )
        return (float(lat), float(lon)) if lat is not None and lon is not None else None

    @property
    def charging(self) -> bool | None:
        state = _charging(self, "chargingStatus", "chargingState")
        return str(state).lower() in {"charging", "active", "on"} if state is not None else None

    @property
    def climatisation_target_temperature(self) -> Any:
        settings = _path(self.sections["climatisation"], "climatisationSettings", default={})
        celsius = _path(settings, "targetTemperature_C")
        if celsius is not None:
            return celsius
        fahrenheit = _path(settings, "targetTemperature_F")
        if fahrenheit is not None:
            return round((float(fahrenheit) - 32) * 5 / 9, 1)
        value = _path(settings, "targetTemperature")
        if value is not None and str(_path(settings, "targetTemperatureUnit", default="celsius")).lower() in {
            "fahrenheit",
            "f",
        }:
            return round((float(value) - 32) * 5 / 9, 1)
        return value

    @property
    def outside_temperature(self) -> Any:
        kelvin = _first(
            self.sections["measurements"],
            (
                ("temperatureOutside_K",),
                ("outsideTemperature_K",),
            ),
        )
        return round(float(kelvin) - 273.15, 1) if kelvin is not None else None

    @property
    def electric_climatisation(self) -> bool | None:
        state = _climate(self, "climatisationStatus", "climatisationState")
        return str(state).lower() not in {"off", "inactive", "stopped"} if state is not None else None

    @property
    def auxiliary_climatisation(self) -> bool | None:
        state = _climate(self, "auxiliaryHeatingStatus", "climatisationState")
        return str(state).lower() not in {"off", "inactive", "stopped"} if state is not None else None

    @property
    def climatisation_without_external_power(self) -> bool | None:
        return _climate(self, "climatisationSettings", "climatisationWithoutExternalPower")

    @property
    def window_heater(self) -> bool | None:
        value = _climate(self, "windowHeatingStatus", "windowHeatingState")
        return str(value).lower() in {"on", "active", "heating"} if value is not None else None

    @property
    def electric_remaining_climatisation_time(self) -> Any:
        return _climate(self, "climatisationStatus", "remainingClimatisationTime_min")

    auxiliary_remaining_climatisation_time = electric_remaining_climatisation_time

    @property
    def last_connected(self) -> str | None:
        return _first(
            self._status,
            (
                ("charging", "batteryStatus", "carCapturedTimestamp"),
                ("climatisation", "climatisationStatus", "carCapturedTimestamp"),
                ("measurements", "carCapturedTimestamp"),
            ),
        )

    @property
    def request_in_progress(self) -> bool:
        pending = self._requests.get("pending", {})
        values = pending.get("requests", pending)
        return bool(values)

    @property
    def is_connection_state_is_online_supported(self) -> bool:
        return True

    @property
    def connection_state_is_online(self) -> bool:
        value = _path(self.sections["readiness"], "readinessStatus", "connectionState")
        return str(value).lower() in {"online", "active", "reachable"}

    is_connection_state_is_active_supported = is_connection_state_is_online_supported
    connection_state_is_active = connection_state_is_online

    is_climatisation_without_external_power_supported = property(
        lambda self: self.climatisation_without_external_power is not None
    )
    is_electric_remaining_climatisation_time_supported = property(
        lambda self: self.electric_remaining_climatisation_time is not None
    )
    is_auxiliary_remaining_climatisation_time_supported = property(
        lambda self: self.auxiliary_remaining_climatisation_time is not None
    )
    is_window_heater_supported = property(lambda self: self.window_heater is not None)

    async def _command(self, topic: str, path: str, *, method: str = "POST", data: Any = None) -> bool:
        request_id = await self._client.command(self.vin, path, method=method, data=data)
        self._requests[topic] = {
            "id": request_id,
            "status": "pending",
            "timestamp": datetime.now(UTC),
        }
        return True

    async def set_charger(self, action: str) -> bool:
        return await self._command("charging", f"charging/{action}", data={})

    async def set_charging_settings(self, setting: str, value: Any) -> bool:
        current = dict(_path(self.sections["charging"], "chargingSettings", default={}))
        field = {
            "battery_target_charge_level": "targetSOC_pct",
            "max_charge_amperage": "maxChargeCurrentAC_A",
            "reduced_ac_charging": "maxChargeCurrentAC",
            "auto_release_ac_connector": "autoUnlockPlugWhenChargedAC",
        }[setting]
        current[field] = value
        return await self._command("charging", "charging/settings", method="PUT", data=current)

    async def set_charging_care_settings(self, value: Any) -> bool:
        return await self._command(
            "charging",
            "charging/care/settings",
            method="PUT",
            data={"batteryCareMode": value},
        )

    async def set_climatisation_settings(self, setting: str, value: Any) -> bool:
        current = dict(_path(self.sections["climatisation"], "climatisationSettings", default={}))
        fields = {
            "climatisation_target_temperature": "targetTemperature",
            "climatisation_without_external_power": "climatisationWithoutExternalPower",
            "automatic_window_heating": "windowHeatingEnabled",
            "zone_front_left": "zoneFrontLeftEnabled",
            "zone_front_right": "zoneFrontRightEnabled",
        }
        current[fields[setting]] = value
        if setting == "climatisation_target_temperature":
            current["targetTemperatureUnit"] = "celsius"
        return await self._command("climatisation", "climatisation/settings", method="PUT", data=current)

    async def set_climatisation(self, action: str) -> bool:
        data: dict[str, Any] = {}
        if action == "start":
            data = {
                "targetTemperature": self.climatisation_target_temperature or 22,
                "targetTemperatureUnit": "celsius",
            }
        return await self._command("climatisation", f"climatisation/{action}", data=data)

    async def set_window_heating(self, action: str) -> bool:
        return await self._command("climatisation", f"windowheating/{action}", data={})

    async def set_auxiliary_climatisation(self, action: str, spin: str) -> bool:
        data = {"spin": spin} if action == "start" else {}
        return await self._command("climatisation", f"auxiliaryheating/{action}", data=data)

    async def set_lock(self, action: str, spin: str) -> bool:
        return await self._command("access", f"access/{action}", data={"spin": spin})

    async def set_refresh(self) -> bool:
        return await self._command("refresh", "vehiclewakeup/vehiclewakeuptrigger/access/wakeup", data={})

    def departure_timer(self, timer_id: int) -> dict[str, Any]:
        timers = _first(
            self.sections,
            (
                ("departureProfiles", "timers"),
                ("departureTimers", "timers"),
            ),
            [],
        )
        return next((item for item in timers if item.get("id") == timer_id), {})

    def timer_attributes(self, timer_id: int) -> dict[str, Any]:
        timer = self.departure_timer(timer_id)
        return {"profile_id": (timer.get("profileIDs") or [None])[0], **timer}

    def is_departure_timer_supported(self, timer_id: int) -> bool:
        return bool(self.departure_timer(timer_id))

    async def update_departure_timer(self, timer_id: int, spin: str, timer_data: dict[str, Any]) -> bool:
        profile_timers = _path(self.sections["departureProfiles"], "timers", default=[])
        if any(timer.get("id") == timer_id for timer in profile_timers):
            timers = [timer_data if timer.get("id") == timer_id else timer for timer in profile_timers]
            return await self._command(
                "departuretimer",
                "departure/profiles",
                method="PUT",
                data={
                    "timers": timers,
                    "profiles": _path(self.sections["departureProfiles"], "profiles", default=[]),
                },
            )
        timers = _path(self.sections["departureTimers"], "timers", default=[])
        timers = [timer_data if timer.get("id") == timer_id else timer for timer in timers]
        return await self._command("departuretimer", "departure/timers", method="PUT", data={"timers": timers})

    def ac_departure_timer(self, timer_id: int) -> dict[str, Any]:
        timers = _path(self.sections["climatisationTimers"], "timers", default=[])
        return next((item for item in timers if item.get("id") == timer_id), {})

    def is_ac_departure_timer_supported(self, timer_id: int) -> bool:
        return bool(self.ac_departure_timer(timer_id))

    async def update_ac_departure_timer(self, timer_id: int, timer_data: dict[str, Any]) -> bool:
        timers = list(_path(self.sections["climatisationTimers"], "timers", default=[]))
        timers = [timer_data if timer.get("id") == timer_id else timer for timer in timers]
        return await self._command(
            "departuretimer",
            "climatisation/timers",
            method="PUT",
            data={"timers": timers},
        )


class Connection:
    """Compatibility connection that owns BFF vehicles."""

    def __init__(
        self,
        session,
        *,
        tokens: dict[str, Any] | None = None,
        language: str = "de-DE",
        spin: str = "",
        token_callback: Callable | None = None,
        **_: Any,
    ) -> None:
        self.client = CariadBffClient(
            session,
            tokens=tokens,
            language=language,
            token_callback=token_callback,
        )
        self.vehicles: list[Vehicle] = []
        self._spin = spin

    @property
    def logged_in(self) -> bool:
        return self.client.logged_in

    async def doLogin(self, *_: Any) -> bool:
        if not self.logged_in:
            return False
        await self.update()
        return True

    async def validate_login(self) -> bool:
        return await self.update()

    async def update(self) -> bool:
        garage = await self.client.garage()
        existing = {vehicle.vin: vehicle for vehicle in self.vehicles}
        self.vehicles = []
        for item in garage:
            vin = str(item.get("vin", ""))
            vehicle = existing.get(vin) or Vehicle(self.client, item, spin=self._spin)
            vehicle._garage = item
            self.vehicles.append(vehicle)
        return True

    async def logout(self) -> None:
        """There is no BFF logout required for a local token holder."""

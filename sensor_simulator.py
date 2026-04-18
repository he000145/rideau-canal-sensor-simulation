# Rideau Canal sensor simulator for Azure IoT Hub demo data.

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import signal
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from azure.iot.device import Message
    from azure.iot.device.aio import IoTHubDeviceClient
    from dotenv import load_dotenv
except ImportError as exc:  # pragma: no cover - depends on local environment
    raise SystemExit(
        "Missing required packages. Run 'python -m pip install -r requirements.txt' first."
    ) from exc


LOGGER_NAME = "rideau_canal_sensor_simulator"
BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config" / "sensor_config.json"


# Raised when the simulator config is missing or invalid.
class ConfigurationError(Exception):
    pass


# Min and max range for one sensor value.
@dataclass(frozen=True)
class MetricRange:
    minimum: float
    maximum: float

    @classmethod
    # Create a range object from one config entry.
    def from_dict(cls, data: dict[str, Any]) -> "MetricRange":
        return cls(minimum=float(data["min"]), maximum=float(data["max"]))

    # Clamp a value to this range.
    def clamp(self, value: float) -> float:
        return max(self.minimum, min(self.maximum, value))


# Allowed ranges for the sensor values in each payload.
@dataclass(frozen=True)
class SensorRanges:
    ice_thickness_cm: MetricRange
    surface_temperature_c: MetricRange
    snow_accumulation_cm: MetricRange
    external_temperature_c: MetricRange

    @classmethod
    # Create all sensor ranges from the config file.
    def from_dict(cls, data: dict[str, Any]) -> "SensorRanges":
        return cls(
            ice_thickness_cm=MetricRange.from_dict(data["iceThicknessCm"]),
            surface_temperature_c=MetricRange.from_dict(data["surfaceTemperatureC"]),
            snow_accumulation_cm=MetricRange.from_dict(data["snowAccumulationCm"]),
            external_temperature_c=MetricRange.from_dict(data["externalTemperatureC"]),
        )


# Device info and tuning values for one canal location.
@dataclass(frozen=True)
class LocationProfile:
    device_id: str
    location: str
    connection_env_var: str
    temperature_bias_c: float
    surface_offset_c: float
    ice_bias_cm: float
    snow_bias_cm: float
    snowfall_probability: float
    starting_values: dict[str, float]
    ranges: SensorRanges

    @classmethod
    # Create one location profile from a config entry.
    def from_dict(
        cls, data: dict[str, Any], default_ranges: SensorRanges
    ) -> "LocationProfile":
        variation = data.get("variation", {})
        return cls(
            device_id=data["deviceId"],
            location=data["location"],
            connection_env_var=data["connectionEnvVar"],
            temperature_bias_c=float(variation.get("temperatureBiasC", 0.0)),
            surface_offset_c=float(variation.get("surfaceOffsetC", 0.0)),
            ice_bias_cm=float(variation.get("iceBiasCm", 0.0)),
            snow_bias_cm=float(variation.get("snowBiasCm", 0.0)),
            snowfall_probability=float(variation.get("snowfallProbability", 0.1)),
            starting_values={
                "iceThicknessCm": float(data["startingValues"]["iceThicknessCm"]),
                "surfaceTemperatureC": float(data["startingValues"]["surfaceTemperatureC"]),
                "snowAccumulationCm": float(data["startingValues"]["snowAccumulationCm"]),
                "externalTemperatureC": float(data["startingValues"]["externalTemperatureC"]),
            },
            ranges=default_ranges,
        )


# Runtime settings for logging and send timing.
@dataclass(frozen=True)
class SimulatorSettings:
    send_interval_seconds: float
    send_jitter_seconds: float
    log_level: str


# Current simulated values for one virtual device.
@dataclass
class SensorState:
    ice_thickness_cm: float
    surface_temperature_c: float
    snow_accumulation_cm: float
    external_temperature_c: float
    target_external_temperature_c: float
    snowfall_rate_cm: float


# Return the current UTC timestamp in payload format.
def utc_now_iso() -> str:
    # Use UTC so timestamps sort consistently across services.
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# Load the simulator JSON config from disk.
def load_json_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        raise ConfigurationError(f"Config file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as config_file:
        return json.load(config_file)


# Load runtime settings from config and environment overrides.
def load_settings(config_data: dict[str, Any]) -> SimulatorSettings:
    defaults = config_data.get("defaults", {})
    simulation_defaults = defaults.get("simulation", {})

    # Allow quick timing tweaks from .env without editing JSON.
    send_interval_seconds = read_float_env(
        "SEND_INTERVAL_SECONDS",
        float(simulation_defaults.get("sendIntervalSeconds", 10)),
    )
    send_jitter_seconds = read_float_env(
        "SEND_JITTER_SECONDS",
        float(simulation_defaults.get("jitterSeconds", 0)),
    )
    log_level = os.getenv("LOG_LEVEL", "INFO").upper()

    if send_interval_seconds <= 0:
        raise ConfigurationError("SEND_INTERVAL_SECONDS must be greater than 0.")
    if send_jitter_seconds < 0:
        raise ConfigurationError("SEND_JITTER_SECONDS cannot be negative.")
    if not isinstance(getattr(logging, log_level, None), int):
        raise ConfigurationError(f"Unsupported LOG_LEVEL value: {log_level}")

    return SimulatorSettings(
        send_interval_seconds=send_interval_seconds,
        send_jitter_seconds=send_jitter_seconds,
        log_level=log_level,
    )


# Read a numeric environment variable with a fallback.
def read_float_env(name: str, default: float) -> float:
    raw_value = os.getenv(name)
    if raw_value in (None, ""):
        return default

    try:
        return float(raw_value)
    except ValueError as exc:
        raise ConfigurationError(f"Environment variable {name} must be numeric.") from exc


# Create all location profiles from the config file.
def load_location_profiles(config_data: dict[str, Any]) -> list[LocationProfile]:
    default_ranges = SensorRanges.from_dict(config_data["defaults"]["ranges"])
    locations = config_data.get("locations", [])
    if not locations:
        raise ConfigurationError("No locations were defined in config/sensor_config.json.")

    return [LocationProfile.from_dict(location, default_ranges) for location in locations]


# Configure and return the simulator logger.
def configure_logging(log_level: str) -> logging.Logger:
    logging.basicConfig(
        level=getattr(logging, log_level),
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    return logging.getLogger(LOGGER_NAME)


class LocationSimulator:
    """Simulate one canal location and send its telemetry."""

    # Set up one simulator instance and its starting state.
    def __init__(
        self,
        profile: LocationProfile,
        connection_string: str,
        settings: SimulatorSettings,
    ) -> None:
        self.profile = profile
        self.connection_string = connection_string
        self.settings = settings
        self.logger = logging.getLogger(LOGGER_NAME)
        self.random = random.Random()
        self.client: IoTHubDeviceClient | None = None
        self.state = self._build_initial_state()

    # Create a slightly randomized starting state.
    def _build_initial_state(self) -> SensorState:
        starting = self.profile.starting_values
        ranges = self.profile.ranges

        # Start near the configured values so each run looks a little different.
        external_temperature_c = ranges.external_temperature_c.clamp(
            starting["externalTemperatureC"] + self.random.uniform(-0.6, 0.6)
        )
        surface_temperature_c = ranges.surface_temperature_c.clamp(
            starting["surfaceTemperatureC"] + self.random.uniform(-0.4, 0.4)
        )
        snow_accumulation_cm = ranges.snow_accumulation_cm.clamp(
            starting["snowAccumulationCm"] + self.random.uniform(-0.5, 0.5)
        )
        ice_thickness_cm = ranges.ice_thickness_cm.clamp(
            starting["iceThicknessCm"] + self.random.uniform(-0.5, 0.5)
        )

        return SensorState(
            ice_thickness_cm=ice_thickness_cm,
            surface_temperature_c=surface_temperature_c,
            snow_accumulation_cm=snow_accumulation_cm,
            external_temperature_c=external_temperature_c,
            target_external_temperature_c=external_temperature_c
            + self.random.uniform(-1.0, 1.0),
            snowfall_rate_cm=max(0.0, self.random.uniform(0.0, 0.08)),
        )

    # Run the main send loop until shutdown is requested.
    async def run(self, stop_event: asyncio.Event) -> None:
        try:
            while not stop_event.is_set():
                payload = self.generate_payload()

                try:
                    await self.send_payload(payload)
                    self.log_success(payload)
                except Exception as exc:  # pragma: no cover - network dependent
                    self.logger.warning(
                        "Send failed | location=%s deviceId=%s error=%s",
                        self.profile.location,
                        self.profile.device_id,
                        exc,
                    )
                    # Drop the client so the next cycle reconnects cleanly.
                    await self.reset_client()

                await self.wait_for_next_cycle(stop_event)
        except asyncio.CancelledError:
            self.logger.info(
                "Cancellation received | location=%s deviceId=%s",
                self.profile.location,
                self.profile.device_id,
            )
            raise
        finally:
            await self.reset_client()

    # Update the state and build one telemetry payload.
    def generate_payload(self) -> dict[str, Any]:
        # Update related values before building the next message.
        self._update_external_temperature()
        self._update_surface_temperature()
        self._update_snow_accumulation()
        self._update_ice_thickness()

        return {
            "deviceId": self.profile.device_id,
            "location": self.profile.location,
            "timestamp": utc_now_iso(),
            "iceThicknessCm": round(self.state.ice_thickness_cm, 2),
            "surfaceTemperatureC": round(self.state.surface_temperature_c, 2),
            "snowAccumulationCm": round(self.state.snow_accumulation_cm, 2),
            "externalTemperatureC": round(self.state.external_temperature_c, 2),
        }

    # Move outside temperature toward a local baseline.
    def _update_external_temperature(self) -> None:
        ranges = self.profile.ranges.external_temperature_c
        baseline_temperature_c = (
            self.profile.starting_values["externalTemperatureC"] + self.profile.temperature_bias_c
        )

        # Move gradually so the readings do not jump around unrealistically.
        self.state.target_external_temperature_c += self.random.uniform(-0.4, 0.4)
        self.state.target_external_temperature_c += (
            baseline_temperature_c - self.state.target_external_temperature_c
        ) * 0.08
        self.state.target_external_temperature_c = ranges.clamp(
            self.state.target_external_temperature_c
        )

        next_external_temperature_c = self.state.external_temperature_c
        next_external_temperature_c += (
            self.state.target_external_temperature_c - next_external_temperature_c
        ) * 0.25
        next_external_temperature_c += self.random.uniform(-0.25, 0.25)
        self.state.external_temperature_c = ranges.clamp(next_external_temperature_c)

    # Adjust surface temperature from air temperature and snow cover.
    def _update_surface_temperature(self) -> None:
        ranges = self.profile.ranges.surface_temperature_c

        # Surface temperature loosely follows the external temperature, with a small local offset.
        desired_surface_temperature_c = (
            self.state.external_temperature_c + self.profile.surface_offset_c
        )
        desired_surface_temperature_c += min(self.state.snow_accumulation_cm, 10.0) * 0.03
        desired_surface_temperature_c += self.random.uniform(-0.35, 0.2)

        next_surface_temperature_c = self.state.surface_temperature_c
        next_surface_temperature_c += (
            desired_surface_temperature_c - next_surface_temperature_c
        ) * 0.45
        self.state.surface_temperature_c = ranges.clamp(next_surface_temperature_c)

    # Update snow depth from snowfall, melt, and local bias.
    def _update_snow_accumulation(self) -> None:
        ranges = self.profile.ranges.snow_accumulation_cm

        if self.random.random() < self.profile.snowfall_probability:
            self.state.snowfall_rate_cm = min(
                0.35,
                self.state.snowfall_rate_cm + self.random.uniform(0.02, 0.08),
            )
        else:
            self.state.snowfall_rate_cm *= 0.82

        melt_rate_cm = 0.0
        # Warmer air or surface temperatures melt snow faster.
        if self.state.external_temperature_c > -1.0 or self.state.surface_temperature_c > -0.5:
            melt_rate_cm = self.random.uniform(0.02, 0.10)
        elif self.state.external_temperature_c > -4.0:
            melt_rate_cm = self.random.uniform(0.0, 0.04)

        snow_change_cm = self.state.snowfall_rate_cm - melt_rate_cm
        snow_change_cm += self.profile.snow_bias_cm * 0.002
        snow_change_cm += self.random.uniform(-0.03, 0.05)
        snow_change_cm = max(-0.25, min(0.35, snow_change_cm))

        next_snow_accumulation_cm = self.state.snow_accumulation_cm + snow_change_cm
        self.state.snow_accumulation_cm = ranges.clamp(next_snow_accumulation_cm)

    # Update ice thickness from recent temperature conditions.
    def _update_ice_thickness(self) -> None:
        ranges = self.profile.ranges.ice_thickness_cm
        average_temperature_c = (
            self.state.external_temperature_c + self.state.surface_temperature_c
        ) / 2

        ice_change_cm = 0.0
        if average_temperature_c <= -12.0:
            ice_change_cm += self.random.uniform(0.03, 0.08)
        elif average_temperature_c <= -7.0:
            ice_change_cm += self.random.uniform(0.01, 0.05)
        elif average_temperature_c >= 0.5:
            ice_change_cm -= self.random.uniform(0.05, 0.12)
        elif average_temperature_c >= -2.0:
            ice_change_cm -= self.random.uniform(0.01, 0.05)

        # Thicker ice is slightly more likely during colder local conditions.
        ice_change_cm += self.profile.ice_bias_cm * 0.003
        if self.state.snow_accumulation_cm > 10.0:
            ice_change_cm -= 0.01

        ice_change_cm = max(-0.12, min(0.12, ice_change_cm))
        next_ice_thickness_cm = self.state.ice_thickness_cm + ice_change_cm
        self.state.ice_thickness_cm = ranges.clamp(next_ice_thickness_cm)

    # Send one telemetry payload to Azure IoT Hub.
    async def send_payload(self, payload: dict[str, Any]) -> None:
        client = await self.get_client()
        message = Message(json.dumps(payload))
        # Mark the body as JSON for downstream consumers.
        message.content_type = "application/json"
        message.content_encoding = "utf-8"
        await client.send_message(message)

    # Return a connected Azure IoT Hub client.
    async def get_client(self) -> IoTHubDeviceClient:
        if self.client is None:
            self.client = IoTHubDeviceClient.create_from_connection_string(
                self.connection_string
            )
            await self.client.connect()
            self.logger.info(
                "Connected device client | location=%s deviceId=%s",
                self.profile.location,
                self.profile.device_id,
            )

        return self.client

    # Close the current client so the next send can reconnect.
    async def reset_client(self) -> None:
        if self.client is None:
            return

        try:
            await self.client.shutdown()
        except Exception as exc:  # pragma: no cover - network dependent
            self.logger.debug(
                "Client shutdown issue ignored | location=%s deviceId=%s error=%s",
                self.profile.location,
                self.profile.device_id,
                exc,
            )
        finally:
            self.client = None

    # Sleep until the next send time or stop early.
    async def wait_for_next_cycle(self, stop_event: asyncio.Event) -> None:
        delay_seconds = self.settings.send_interval_seconds
        if self.settings.send_jitter_seconds > 0:
            delay_seconds += self.random.uniform(
                -self.settings.send_jitter_seconds,
                self.settings.send_jitter_seconds,
            )

        delay_seconds = max(1.0, delay_seconds)

        try:
            # Stop waiting early during shutdown.
            await asyncio.wait_for(stop_event.wait(), timeout=delay_seconds)
        except asyncio.TimeoutError:
            return

    # Log one successful telemetry send.
    def log_success(self, payload: dict[str, Any]) -> None:
        self.logger.info(
            "Telemetry sent | location=%s timestamp=%s ice=%.2fcm surface=%.2fC snow=%.2fcm external=%.2fC",
            payload["location"],
            payload["timestamp"],
            payload["iceThicknessCm"],
            payload["surfaceTemperatureC"],
            payload["snowAccumulationCm"],
            payload["externalTemperatureC"],
        )


# Check that every configured device has a connection string.
def validate_connection_strings(profiles: list[LocationProfile]) -> dict[str, str]:
    missing_env_vars = [
        profile.connection_env_var
        for profile in profiles
        if not os.getenv(profile.connection_env_var, "").strip()
    ]
    if missing_env_vars:
        missing_list = ", ".join(missing_env_vars)
        raise ConfigurationError(
            "Missing required environment variables: "
            f"{missing_list}. Copy .env.example to .env and fill in the device connection strings."
        )

    return {
        profile.device_id: os.getenv(profile.connection_env_var, "").strip()
        for profile in profiles
    }


# Register Ctrl+C and termination handlers when supported.
def install_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for handled_signal in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(handled_signal, stop_event.set)
        except NotImplementedError:
            # Some Windows event loops do not support asyncio signal handlers.
            continue


# Load config, start all simulators, and wait for shutdown.
async def run_simulator() -> None:
    load_dotenv(BASE_DIR / ".env")
    config_data = load_json_config(CONFIG_PATH)
    settings = load_settings(config_data)
    logger = configure_logging(settings.log_level)

    profiles = load_location_profiles(config_data)
    connection_strings = validate_connection_strings(profiles)
    stop_event = asyncio.Event()
    install_signal_handlers(stop_event)

    # Run one async simulator per configured location.
    simulators = [
        LocationSimulator(
            profile=profile,
            connection_string=connection_strings[profile.device_id],
            settings=settings,
        )
        for profile in profiles
    ]

    logger.info(
        "Starting Rideau Canal sensor simulator with %s devices.",
        len(simulators),
    )
    logger.info(
        "Send interval configured to %.2f seconds with jitter %.2f seconds.",
        settings.send_interval_seconds,
        settings.send_jitter_seconds,
    )
    logger.info("Press Ctrl+C to stop the simulator.")

    tasks = [asyncio.create_task(simulator.run(stop_event)) for simulator in simulators]

    try:
        await asyncio.gather(*tasks)
    finally:
        stop_event.set()
        logger.info("Shutdown requested. Closing device clients.")
        # Keep shutdown moving even if one task already failed.
        await asyncio.gather(*tasks, return_exceptions=True)


# Run the simulator from the command line.
def main() -> None:
    try:
        asyncio.run(run_simulator())
    except KeyboardInterrupt:
        logging.getLogger(LOGGER_NAME).info("Simulator stopped by user.")
    except ConfigurationError as exc:
        raise SystemExit(f"Configuration error: {exc}") from exc


if __name__ == "__main__":
    main()

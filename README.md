# Rideau Canal Sensor Simulation

## 1. Overview

This repository contains the IoT sensor simulator for the CST8916 final project. It simulates three Rideau Canal Skateway monitoring locations in Ottawa and sends JSON telemetry to Azure IoT Hub at a configurable interval.

The simulator is responsible for generating sensor readings for:

- Dow's Lake
- Fifth Avenue
- NAC

Each simulated device sends telemetry for:

- ice thickness
- surface temperature
- snow accumulation
- external temperature
- timestamp
- location
- device identifier

### What the simulator does

- simulates three canal locations in one Python application
- sends telemetry to Azure IoT Hub every 10 seconds by default
- produces structured JSON messages for downstream processing
- supports environment-based configuration
- uses location settings from a JSON config file

### Technologies Used

- Python
- Azure IoT Device SDK for Python (`azure-iot-device`)
- `python-dotenv`
- JSON configuration file for location settings

## 2. Prerequisites

Before running this simulator, make sure you have:

- Python 3.11 or later
- `pip`
- an Azure IoT Hub
- three registered IoT Hub devices
- one device connection string for each monitored location
- internet access for sending telemetry to Azure

## 3. Installation

Install the required dependencies from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## 4. Configuration

Create a local environment file based on `.env.example`:

```powershell
copy .env.example .env
```

Update `.env` with your Azure IoT Hub device connection strings and runtime settings.

```env
DEVICE_CONNECTION_STRING_DOWS_LAKE=<your_device_connection_string>
DEVICE_CONNECTION_STRING_FIFTH_AVENUE=<your_device_connection_string>
DEVICE_CONNECTION_STRING_NAC=<your_device_connection_string>
SEND_INTERVAL_SECONDS=10
LOG_LEVEL=INFO
```

Optional setting:

```env
SEND_JITTER_SECONDS=0
```

The simulator also loads location-specific settings from:

- `config/sensor_config.json`

## 5. Usage

Run the simulator from the repository root:

```powershell
python sensor_simulator.py
```

The simulator keeps running until you stop it with `Ctrl+C`.

Example console output:

```text
2026-04-17 22:30:00 | INFO | Starting Rideau Canal sensor simulator with 3 devices.
2026-04-17 22:30:00 | INFO | Connected device client | location=Dow's Lake deviceId=device-dows-lake
2026-04-17 22:30:00 | INFO | Connected device client | location=Fifth Avenue deviceId=device-fifth-avenue
2026-04-17 22:30:01 | INFO | Connected device client | location=NAC deviceId=device-nac
2026-04-17 22:30:10 | INFO | Telemetry sent | location=Dow's Lake timestamp=2026-04-18T02:30:10Z ice=34.62cm surface=-8.90C snow=6.41cm external=-11.54C
```

## 6. Code Structure

### Main Components

- `sensor_simulator.py`  
  Main simulator script. It handles configuration loading, device client setup, telemetry generation, message sending, logging, and shutdown behavior.

- `config/sensor_config.json`  
  Stores location-specific configuration such as baseline values, ranges, and variation settings used by the simulator.

- `.env.example`  
  Provides an example of the environment variables required to run the simulator.

- `requirements.txt`  
  Lists the Python dependencies required by the project.

### Key Functions

The main script includes logic for:

- loading configuration from environment variables and JSON
- creating device clients for each location
- generating sensor readings
- formatting telemetry messages as JSON
- sending telemetry to Azure IoT Hub
- handling shutdown cleanly when the simulator is stopped

## 7. Sensor Data Format

Each telemetry message is sent as a JSON object.

### JSON Schema

| Field | Type | Description |
|---|---|---|
| `deviceId` | string | Azure IoT Hub device identifier |
| `location` | string | Canal monitoring location |
| `timestamp` | string | UTC timestamp in ISO 8601 format |
| `iceThicknessCm` | number | Simulated ice thickness in centimeters |
| `surfaceTemperatureC` | number | Simulated surface temperature in Celsius |
| `snowAccumulationCm` | number | Simulated snow accumulation in centimeters |
| `externalTemperatureC` | number | Simulated outside air temperature in Celsius |

### Example Output

```json
{
  "deviceId": "device-dows-lake",
  "location": "Dow's Lake",
  "timestamp": "2026-01-25T14:10:00Z",
  "iceThicknessCm": 34.62,
  "surfaceTemperatureC": -8.90,
  "snowAccumulationCm": 6.41,
  "externalTemperatureC": -11.54
}
```

## 8. Troubleshooting

### Missing dependencies

If Python packages are missing, reinstall them with:

```powershell
python -m pip install -r requirements.txt
```

### Missing environment variables

If the simulator cannot start correctly, check that `.env` exists and contains all three device connection strings.

### Invalid connection strings

Make sure each connection string comes from the correct registered device in Azure IoT Hub.

### No telemetry appearing in Azure

If the simulator runs but IoT Hub does not show messages:

- verify the connection strings
- confirm internet access
- confirm the correct IoT Hub devices are being used

### Simulator stops unexpectedly

Check the terminal logs for configuration or connection errors, then restart the simulator after fixing the problem.

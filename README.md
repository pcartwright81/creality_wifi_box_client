# Creality WiFi Box Client

A Python async client library for interacting with the Creality WiFi Box API.

## Installation

```bash
pip install creality-wifi-box-client
```

## Features

- ✨ Async/await support with proper resource management
- 🔒 Type-safe with full type hints
- 🛡️ Comprehensive error handling
- ⚡ Efficient session reuse
- 📦 Pydantic data validation
- 🧪 100% test coverage

## Quick Start

### Basic Usage

```python
import asyncio
from creality_wifi_box_client import CrealityWifiBoxClient


async def main() -> None:
    # Create client with context manager (recommended)
    async with CrealityWifiBoxClient("192.168.1.100", 8080) as client:
        # Get printer info
        info = await client.get_info()
        print(f"Printer Model: {info.model}")
        print(f"Print Progress: {info.print_progress}%")
        print(f"Nozzle Temperature: {info.nozzle_temp}°C")
        print(f"Bed Temperature: {info.bed_temp}°C")

        # Control print job
        await client.pause_print()
        await asyncio.sleep(5)
        await client.resume_print()


asyncio.run(main())
```

### Manual Session Management

```python
async def main() -> None:
    client = CrealityWifiBoxClient("192.168.1.100", 8080, timeout=30)

    try:
        info = await client.get_info()
        print(f"Current file: {info.print_name}")
    finally:
        await client.close()
```

## API Reference

### CrealityWifiBoxClient

#### Constructor

```python
CrealityWifiBoxClient(
    box_ip: str,
    box_port: int,
    timeout: float = 30.0,
    session: aiohttp.ClientSession | None = None,
)
```

**Parameters:**
- `box_ip`: IPv4/IPv6 address or hostname of the WiFi Box
- `box_port`: Port number (`1`–`65535`, typically `8080`)
- `timeout`: Request timeout in seconds (default: `30.0`)
- `session`: Optional external `aiohttp.ClientSession` to share (not closed by the client)

#### Methods

##### `async get_info() -> BoxInfo`

Retrieves comprehensive printer and box information.

**Returns:** `BoxInfo` object with device data (sensitive fields like `wifipasswd`, `did_string`, `api_license`, and `init_string` are wrapped in Pydantic `SecretStr`)

**Raises:**
- `ClientConnectionError`: Connection to box failed
- `HttpResponseError`: Box returned a non-2xx HTTP status (subclass of `ClientConnectionError`, exposes `.status`)
- `RequestTimeoutError`: Request timed out
- `InvalidResponseError`: Malformed or oversized response

##### `async pause_print() -> None`

Pauses the current print job.

**Raises:**
- `ClientConnectionError`: Connection failed
- `HttpResponseError`: Non-2xx HTTP status
- `RequestTimeoutError`: Request timed out
- `InvalidResponseError`: Malformed response
- `CommandError`: Command failed on the box

##### `async resume_print() -> None`

Resumes a paused print job.

##### `async stop_print() -> None`

Stops the current print job.

##### `async close() -> None`

Closes the client-owned session and cleans up resources. Called automatically when using context manager. Has no effect on an externally injected session.

### BoxInfo

The `BoxInfo` class contains printer and box information with the following key fields:

**Network:**
- `wanip`, `ssid`, `net_ip`, `wifipasswd` (`SecretStr`)

**Temperatures:**
- `nozzle_temp`, `bed_temp`, `chamber_temp` (`float`)

**Print Status:**
- `print_name`, `print_progress`, `state`, `pause`
- `print_left_time`, `print_job_time`
- `layer`, `total_layer`

**Device Info:**
- `model`, `box_version`, `model_version`
- `filament_type`, `consumables_len`
- `error` (`int`), `has_error` (`bool` property)

## Error Handling

The library provides specific exceptions for different error scenarios:

```python
from creality_wifi_box_client import (
    CrealityWifiBoxClient,
    ClientConnectionError,
    HttpResponseError,
    RequestTimeoutError,
    CommandError,
    InvalidResponseError,
)


async def safe_print_control() -> None:
    async with CrealityWifiBoxClient("192.168.1.100", 8080) as client:
        try:
            await client.pause_print()
        except HttpResponseError as err:
            print(f"HTTP error from printer: {err.status}")
        except ClientConnectionError:
            print("Could not connect to printer")
        except RequestTimeoutError:
            print("Request timed out")
        except CommandError as err:
            print(f"Command failed on the printer (error code: {err.error_code})")
        except InvalidResponseError:
            print("Received invalid response")
```

## Development

### Setup

```bash
# Clone repository
git clone https://github.com/pcartwright81/creality_wifi_box_client.git
cd creality_wifi_box_client

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install with dev dependencies
pip install -e .[dev,test]
```

### Testing

```bash
# Run tests with coverage
pytest

# Run linting and type checks
ruff check .
ruff format . --check
mypy creality_wifi_box_client tests
```

## License

MIT License - see [LICENSE](LICENSE) file for details.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## Credits

Created by Patrick Cartwright (@pcartwright81)

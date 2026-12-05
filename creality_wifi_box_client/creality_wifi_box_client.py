"""API client for the Creality WiFi Box."""

import asyncio
import ipaddress
import json
import logging
import math
import re
from types import TracebackType
from typing import Self

import aiohttp
from yarl import URL

from .box_info import BoxInfo
from .exceptions import (
    ClientConnectionError,
    CommandError,
    HttpResponseError,
    InvalidResponseError,
    RequestTimeoutError,
)

_LOGGER = logging.getLogger(__name__)

MIN_PORT = 1
MAX_PORT = 65535
DEFAULT_TIMEOUT = 30.0
MAX_CONNECT_TIMEOUT = 10.0
DEFAULT_CONNECTOR_LIMIT = 4
MAX_RESPONSE_BYTES = 1_048_576  # 1 MiB

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\.?$",
)


def _validate_host(host: str) -> str:
    """Validate an IPv4/IPv6 address or RFC-1123 hostname."""
    if not host or any(c.isspace() for c in host):
        msg = f"Invalid host: {host!r}"
        raise ValueError(msg)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not _HOSTNAME_RE.match(host):
            msg = f"Invalid IP address or hostname: {host!r}"
            raise ValueError(msg) from None
    return host


class CrealityWifiBoxClient:
    """
    A client for interacting with the Creality WiFi Box API.

    Example:
        async with CrealityWifiBoxClient("192.168.1.100", 8080) as client:
            info = await client.get_info()
            print(f"Printer: {info.model}")
            print(f"Progress: {info.print_progress}%")

            await client.pause_print()

    """

    def __init__(
        self,
        box_ip: str,
        box_port: int,
        timeout: float = DEFAULT_TIMEOUT,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        """
        Initialize the CrealityWifiBoxClient with validated connection parameters.

        Args:
            box_ip: IP address or hostname of the WiFi Box
            box_port: Port number of the WiFi Box (1-65535)
            timeout: Request timeout in seconds (default: 30.0)
            session: Optional external aiohttp.ClientSession to reuse

        Raises:
            ValueError: If box_ip, box_port, or timeout is invalid

        """
        validated_host = _validate_host(box_ip)
        if isinstance(box_port, bool) or not (MIN_PORT <= box_port <= MAX_PORT):
            msg = f"box_port must be an integer between {MIN_PORT} and {MAX_PORT}, got {box_port!r}"
            raise ValueError(msg)
        if isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
            msg = f"timeout must be a positive finite number, got {timeout!r}"
            raise ValueError(msg)

        # '/protocal.csp' is intentionally spelled to match the Creality WiFi Box firmware.
        self._base_url: URL = URL.build(
            scheme="http",
            host=validated_host,
            port=box_port,
            path="/protocal.csp",
        )
        self.base_url: str = str(self._base_url)
        self._session: aiohttp.ClientSession | None = session
        self._owns_session: bool = session is None
        self._session_lock = asyncio.Lock()
        self._timeout = aiohttp.ClientTimeout(
            total=timeout,
            sock_connect=min(timeout, MAX_CONNECT_TIMEOUT),
        )

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create an aiohttp session."""
        async with self._session_lock:
            if self._session is None or self._session.closed:
                if not self._owns_session:
                    msg = "Injected aiohttp.ClientSession is closed"
                    raise ClientConnectionError(msg)
                connector = aiohttp.TCPConnector(limit=DEFAULT_CONNECTOR_LIMIT)
                self._session = aiohttp.ClientSession(
                    timeout=self._timeout,
                    connector=connector,
                )
            return self._session

    async def close(self) -> None:
        """Close the owned client session and cleanup resources."""
        async with self._session_lock:
            session = self._session
            if not self._owns_session or session is None:
                return
            self._session = None
        if not session.closed:
            await session.close()

    async def __aenter__(self) -> Self:
        """Enter the async context manager."""
        await self._get_session()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Exit the async context manager and cleanup resources."""
        await self.close()

    @staticmethod
    async def _read_bounded(
        response: aiohttp.ClientResponse,
        max_bytes: int = MAX_RESPONSE_BYTES,
    ) -> bytes:
        """Read response body up to max_bytes to prevent unbounded memory growth."""
        data = await response.content.read(max_bytes + 1)
        if len(data) > max_bytes:
            msg = f"Response exceeded maximum allowed size of {max_bytes} bytes"
            raise InvalidResponseError(msg)
        return data

    async def _request(self, params: dict[str, str], operation: str) -> bytes:
        """Execute a GET request against the WiFi Box with unified error handling."""
        _LOGGER.debug("Sending '%s' request to %s", operation, self._base_url)
        try:
            session = await self._get_session()
            async with session.get(
                self._base_url,
                params=params,
                timeout=self._timeout,
                allow_redirects=False,
            ) as response:
                response.raise_for_status()
                return await self._read_bounded(response)
        except (TimeoutError, aiohttp.ServerTimeoutError) as e:
            _LOGGER.warning("Request '%s' to WiFi Box timed out", operation)
            msg = f"Request '{operation}' to WiFi Box timed out"
            raise RequestTimeoutError(msg) from e
        except aiohttp.ClientResponseError as e:
            _LOGGER.warning("HTTP error during '%s': %s %s", operation, e.status, e.message)
            msg = f"HTTP error during '{operation}': {e.status} {e.message}"
            raise HttpResponseError(e.status, msg) from e
        except aiohttp.ClientPayloadError as e:
            _LOGGER.warning("Corrupted response payload during '%s': %s", operation, e)
            msg = f"Corrupted or incomplete response during '{operation}': {e}"
            raise InvalidResponseError(msg) from e
        except aiohttp.ClientError as e:
            _LOGGER.warning("Connection error during '%s': %s", operation, e)
            msg = f"Failed to connect to WiFi Box during '{operation}': {e}"
            raise ClientConnectionError(msg) from e

    async def get_info(self) -> BoxInfo:
        """
        Send a GET request to retrieve device information.

        Returns:
            BoxInfo object containing all device information

        Raises:
            ClientConnectionError: If connection to the box fails
            HttpResponseError: If the box returns a non-2xx HTTP status
            RequestTimeoutError: If the request times out
            InvalidResponseError: If the response is invalid or malformed

        """
        raw_body = await self._request(
            {"fname": "Info", "opt": "main", "function": "get"},
            operation="get_info",
        )
        try:
            return BoxInfo.model_validate_json(raw_body)
        except ValueError as e:
            msg = f"Invalid response from WiFi Box: {e}"
            raise InvalidResponseError(msg) from e

    async def pause_print(self) -> None:
        """
        Pause the current print job.

        Raises:
            ClientConnectionError: If connection to the box fails
            HttpResponseError: If the box returns a non-2xx HTTP status
            RequestTimeoutError: If the request times out
            InvalidResponseError: If the response is malformed
            CommandError: If the command fails

        """
        await self._send_command(
            {"fname": "net", "opt": "iot_conf", "function": "set", "pause": "1"},
            "pause print",
        )

    async def resume_print(self) -> None:
        """
        Resume the current print job.

        Raises:
            ClientConnectionError: If connection to the box fails
            HttpResponseError: If the box returns a non-2xx HTTP status
            RequestTimeoutError: If the request times out
            InvalidResponseError: If the response is malformed
            CommandError: If the command fails

        """
        await self._send_command(
            {"fname": "net", "opt": "iot_conf", "function": "set", "pause": "0"},
            "resume print",
        )

    async def stop_print(self) -> None:
        """
        Stop the current print job.

        Raises:
            ClientConnectionError: If connection to the box fails
            HttpResponseError: If the box returns a non-2xx HTTP status
            RequestTimeoutError: If the request times out
            InvalidResponseError: If the response is malformed
            CommandError: If the command fails

        """
        await self._send_command(
            {"fname": "net", "opt": "iot_conf", "function": "set", "stop": "1"},
            "stop print",
        )

    async def _send_command(self, params: dict[str, str], command_name: str) -> None:
        """
        Send a command to the WiFi Box.

        Args:
            params: Query parameters for the command
            command_name: Human-readable command name for error messages

        Raises:
            ClientConnectionError: If connection to the box fails
            HttpResponseError: If the box returns a non-2xx HTTP status
            RequestTimeoutError: If the request times out
            InvalidResponseError: If the response is malformed
            CommandError: If the command fails

        """
        raw_body = await self._request(params, operation=command_name)
        if not self._parse_command_success(raw_body):
            msg = f"Command '{command_name}' failed"
            raise CommandError(msg)

    @staticmethod
    def _parse_command_success(raw_payload: bytes | str) -> bool:
        """
        Parse a command JSON payload and return whether it succeeded.

        Args:
            raw_payload: Raw JSON response bytes or string from the box

        Returns:
            True if no error (error == 0), False otherwise

        Raises:
            InvalidResponseError: If payload is invalid JSON or lacks a valid 'error' field

        """
        try:
            data = json.loads(raw_payload)
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            msg = f"Invalid JSON in command response: {e}"
            raise InvalidResponseError(msg) from e

        if not isinstance(data, dict) or "error" not in data:
            msg = "Command response missing required 'error' field"
            raise InvalidResponseError(msg)

        error_val = data["error"]
        if isinstance(error_val, bool):
            return not error_val
        if isinstance(error_val, int):
            return error_val == 0
        if isinstance(error_val, str):
            stripped = error_val.strip()
            if stripped.lstrip("-").isdigit():
                return int(stripped) == 0

        msg = f"Unexpected 'error' value in command response: {error_val!r}"
        raise InvalidResponseError(msg)

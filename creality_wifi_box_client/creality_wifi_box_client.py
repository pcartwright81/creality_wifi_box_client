"""API client for the Creality WiFi Box."""

import asyncio
import ipaddress
import json
import logging
import math
import re
from collections.abc import Mapping
from types import MappingProxyType, TracebackType
from typing import Final, Self

import aiohttp
from pydantic import ValidationError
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

MIN_PORT: Final = 1
MAX_PORT: Final = 65535
DEFAULT_TIMEOUT: Final = 30.0
MAX_CONNECT_TIMEOUT: Final = 10.0
DEFAULT_CONNECTOR_LIMIT: Final = 4
MAX_RESPONSE_BYTES: Final = 1_048_576  # 1 MiB
READ_CHUNK_SIZE: Final = 65_536  # 64 KiB
HTTP_OK_MIN: Final = 200
HTTP_OK_MAX: Final = 300
MAX_ERROR_DETAIL_LENGTH: Final = 200

# '/protocal.csp' is intentionally spelled to match the Creality WiFi Box firmware.
_PROTOCOL_PATH: Final = "/protocal.csp"
_GET_INFO_PARAMS: Final[Mapping[str, str]] = MappingProxyType(
    {"fname": "Info", "opt": "main", "function": "get"},
)
_PAUSE_PRINT_PARAMS: Final[Mapping[str, str]] = MappingProxyType(
    {"fname": "net", "opt": "iot_conf", "function": "set", "pause": "1"},
)
_RESUME_PRINT_PARAMS: Final[Mapping[str, str]] = MappingProxyType(
    {"fname": "net", "opt": "iot_conf", "function": "set", "pause": "0"},
)
_STOP_PRINT_PARAMS: Final[Mapping[str, str]] = MappingProxyType(
    {"fname": "net", "opt": "iot_conf", "function": "set", "stop": "1"},
)

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}\Z)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\.?\Z",
    re.ASCII,
)
_ASCII_INT_RE = re.compile(r"^[+-]?[0-9]{1,32}\Z")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


def _sanitize_text(text: str, max_length: int = MAX_ERROR_DETAIL_LENGTH) -> str:
    """Remove control characters and bound length for safe logs and error messages."""
    cleaned = _CONTROL_CHAR_RE.sub(" ", text).strip()
    if len(cleaned) > max_length:
        return f"{cleaned[:max_length]}..."
    return cleaned


def _format_validation_error(err: ValidationError) -> str:
    """Format a Pydantic ValidationError without exposing raw payload values."""
    parts: list[str] = []
    for error in err.errors(include_input=False, include_url=False):
        loc = ".".join(str(segment) for segment in error["loc"])
        message = error["msg"]
        parts.append(f"{loc}: {message}" if loc else message)
    return _sanitize_text("; ".join(parts))


def _validate_host(host: str) -> str:
    """Validate an IPv4/IPv6 address (without zone ID) or RFC-1123/3696 hostname."""
    if not isinstance(host, str) or not host or any(c.isspace() for c in host):
        msg = f"Invalid host: {host!r}"
        raise ValueError(msg)
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        if not _HOSTNAME_RE.match(host):
            msg = f"Invalid IP address or hostname: {host!r}"
            raise ValueError(msg) from None
        # Reject all-numeric final labels (RFC 3696 §2) to block octal/decimal/short IPv4 bypasses.
        final_label = host.rstrip(".").rsplit(".", maxsplit=1)[-1]
        if final_label.isdigit():
            msg = f"Invalid IP address or hostname: {host!r}"
            raise ValueError(msg) from None
        return host

    if isinstance(addr, ipaddress.IPv6Address) and addr.scope_id is not None:
        msg = f"Invalid host: scoped IPv6 addresses with zone IDs are not supported: {host!r}"
        raise ValueError(msg)
    return addr.compressed


def _validate_port(port: int) -> int:
    """Validate a TCP port number in the inclusive range 1..65535."""
    if isinstance(port, bool) or not isinstance(port, int) or not (MIN_PORT <= port <= MAX_PORT):
        msg = f"box_port must be an integer between {MIN_PORT} and {MAX_PORT}, got {port!r}"
        raise ValueError(msg)
    return port


def _validate_timeout(timeout: float) -> float:
    """Validate a positive finite request timeout in seconds."""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        msg = f"timeout must be a positive finite number, got {timeout!r}"
        raise ValueError(msg)
    return float(timeout)


def _validate_session(session: aiohttp.ClientSession | None) -> aiohttp.ClientSession | None:
    """Validate an optional injected aiohttp.ClientSession."""
    if session is not None and not isinstance(session, aiohttp.ClientSession):
        msg = f"session must be an aiohttp.ClientSession or None, got {type(session).__name__}"
        raise TypeError(msg)
    return session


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
            TypeError: If session is not None or an aiohttp.ClientSession

        """
        validated_host = _validate_host(box_ip)
        validated_port = _validate_port(box_port)
        validated_timeout = _validate_timeout(timeout)
        validated_session = _validate_session(session)

        self._base_url: URL = URL.build(
            scheme="http",
            host=validated_host,
            port=validated_port,
            path=_PROTOCOL_PATH,
        )
        self._base_url_str: str = str(self._base_url)
        self._timeout_seconds: float = validated_timeout
        self._session: aiohttp.ClientSession | None = validated_session
        self._owns_session: bool = validated_session is None
        self._session_lock = asyncio.Lock()
        self._timeout = aiohttp.ClientTimeout(
            total=validated_timeout,
            sock_connect=min(validated_timeout, MAX_CONNECT_TIMEOUT),
        )

    @property
    def base_url(self) -> str:
        """Return the base endpoint URL for the WiFi Box."""
        return self._base_url_str

    @property
    def timeout(self) -> float:
        """Return the configured request timeout in seconds."""
        return self._timeout_seconds

    def __repr__(self) -> str:
        """Return a safe debug representation of the client."""
        return f"{type(self).__name__}(base_url={self._base_url_str!r}, timeout={self._timeout_seconds!r})"

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create an aiohttp session."""
        async with self._session_lock:
            if self._session is None or self._session.closed:
                if not self._owns_session:
                    msg = "Injected aiohttp.ClientSession is closed"
                    raise ClientConnectionError(msg)
                connector = aiohttp.TCPConnector(limit=DEFAULT_CONNECTOR_LIMIT)
                try:
                    self._session = aiohttp.ClientSession(
                        timeout=self._timeout,
                        connector=connector,
                        cookie_jar=aiohttp.DummyCookieJar(),
                    )
                except Exception:
                    await connector.close()
                    raise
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
        """Read response body incrementally up to max_bytes to prevent truncation and OOM."""
        content_length = response.content_length
        if isinstance(content_length, int) and content_length > max_bytes:
            msg = f"Response exceeded maximum allowed size of {max_bytes} bytes"
            raise InvalidResponseError(msg)

        chunks = bytearray()
        while True:
            remaining = (max_bytes + 1) - len(chunks)
            chunk = await response.content.read(min(READ_CHUNK_SIZE, remaining))
            if not chunk:
                break
            chunks.extend(chunk)
            if len(chunks) > max_bytes:
                msg = f"Response exceeded maximum allowed size of {max_bytes} bytes"
                raise InvalidResponseError(msg)
        return bytes(chunks)

    async def _request(self, params: Mapping[str, str], operation: str) -> bytes:
        """Execute a GET request against the WiFi Box with unified error handling."""
        _LOGGER.debug("Sending '%s' request to %s", operation, self._base_url_str)
        try:
            session = await self._get_session()
            async with session.get(
                self._base_url,
                params=params,
                timeout=self._timeout,
                allow_redirects=False,
            ) as response:
                response.raise_for_status()
                if not (HTTP_OK_MIN <= response.status < HTTP_OK_MAX):
                    reason = _sanitize_text(response.reason or "")
                    _LOGGER.warning(
                        "HTTP error during '%s': %s %s",
                        operation,
                        response.status,
                        reason,
                    )
                    msg = f"HTTP error during '{operation}': {response.status} {reason}".rstrip()
                    raise HttpResponseError(response.status, msg)
                return await self._read_bounded(response)
        except (TimeoutError, aiohttp.ServerTimeoutError) as e:
            _LOGGER.warning("Request '%s' to WiFi Box timed out", operation)
            msg = f"Request '{operation}' to WiFi Box timed out"
            raise RequestTimeoutError(msg) from e
        except aiohttp.ClientResponseError as e:
            message = _sanitize_text(e.message)
            _LOGGER.warning("HTTP error during '%s': %s %s", operation, e.status, message)
            msg = f"HTTP error during '{operation}': {e.status} {message}".rstrip()
            raise HttpResponseError(e.status, msg) from e
        except aiohttp.ClientPayloadError as e:
            detail = _sanitize_text(str(e))
            _LOGGER.warning("Corrupted response payload during '%s': %s", operation, detail)
            msg = f"Corrupted or incomplete response during '{operation}': {detail}"
            raise InvalidResponseError(msg) from e
        except aiohttp.ClientError as e:
            detail = _sanitize_text(str(e))
            _LOGGER.warning("Connection error during '%s': %s", operation, detail)
            msg = f"Failed to connect to WiFi Box during '{operation}': {detail}"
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
        raw_body = await self._request(_GET_INFO_PARAMS, operation="get_info")
        try:
            return BoxInfo.model_validate_json(raw_body)
        except ValidationError as e:
            details = _format_validation_error(e)
            _LOGGER.warning("Invalid response from WiFi Box during 'get_info': %s", details)
            msg = f"Invalid response from WiFi Box: {details}"
            raise InvalidResponseError(msg) from None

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
        await self._send_command(_PAUSE_PRINT_PARAMS, "pause print")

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
        await self._send_command(_RESUME_PRINT_PARAMS, "resume print")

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
        await self._send_command(_STOP_PRINT_PARAMS, "stop print")

    async def _send_command(self, params: Mapping[str, str], command_name: str) -> None:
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
        error_code = self._parse_command_error_code(raw_body)
        if error_code != 0:
            _LOGGER.warning("Command '%s' failed (error_code=%s)", command_name, error_code)
            msg = (
                f"Command '{command_name}' failed (error code: {error_code})"
                if error_code is not None
                else f"Command '{command_name}' failed"
            )
            raise CommandError(msg, error_code=error_code)

    @staticmethod
    def _parse_command_error_code(raw_payload: bytes | str) -> int | None:
        """
        Parse a command JSON payload and return its integer error code.

        Args:
            raw_payload: Raw JSON response bytes or string from the box

        Returns:
            0 on success, a non-zero integer error code, or None for boolean True failure

        Raises:
            InvalidResponseError: If payload is invalid JSON or lacks a valid 'error' field

        """
        try:
            data = json.loads(raw_payload)
        except (ValueError, RecursionError) as e:
            detail = _sanitize_text(str(e))
            msg = f"Invalid JSON in command response: {detail}"
            raise InvalidResponseError(msg) from None

        if not isinstance(data, dict) or "error" not in data:
            msg = "Command response missing required 'error' field"
            raise InvalidResponseError(msg)

        error_val = data["error"]
        if isinstance(error_val, bool):
            return 0 if not error_val else None
        if isinstance(error_val, int):
            return error_val
        if isinstance(error_val, str):
            stripped = error_val.strip()
            if _ASCII_INT_RE.match(stripped):
                return int(stripped)

        msg = f"Unexpected 'error' value of type {type(error_val).__name__} in command response"
        raise InvalidResponseError(msg)

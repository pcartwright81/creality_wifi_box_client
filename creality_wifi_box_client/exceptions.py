"""Custom exceptions for the Creality WiFi Box client."""

from typing import Self


class CrealityWifiBoxError(Exception):
    """Base exception for Creality WiFi Box errors."""


class ClientConnectionError(CrealityWifiBoxError):
    """Raised when connection to the box fails."""


class HttpResponseError(ClientConnectionError):
    """Raised when the box responds with a non-2xx HTTP status code."""

    def __init__(self, status: int, message: str) -> None:
        """Initialize HttpResponseError with the HTTP status code and message."""
        self.status = status
        super().__init__(message)

    def __reduce__(self) -> tuple[type[Self], tuple[int, str]]:
        """Preserve HTTP status code and message across pickling."""
        return (type(self), (self.status, str(self)))


class RequestTimeoutError(CrealityWifiBoxError):
    """Raised when a request times out."""


class InvalidResponseError(CrealityWifiBoxError):
    """Raised when the box returns an invalid response."""


class CommandError(CrealityWifiBoxError):
    """Raised when a command fails on the box."""

    def __init__(self, message: str, error_code: int | None = None) -> None:
        """Initialize CommandError with a message and optional device error code."""
        self.error_code = error_code
        super().__init__(message)

    def __reduce__(self) -> tuple[type[Self], tuple[str, int | None]]:
        """Preserve message and device error code across pickling."""
        return (type(self), (str(self), self.error_code))

"""Custom exceptions for the Creality WiFi Box client."""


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


class RequestTimeoutError(CrealityWifiBoxError):
    """Raised when a request times out."""


class InvalidResponseError(CrealityWifiBoxError):
    """Raised when the box returns an invalid response."""


class CommandError(CrealityWifiBoxError):
    """Raised when a command fails on the box."""

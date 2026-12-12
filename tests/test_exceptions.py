"""Tests for custom exceptions."""

import pickle

from creality_wifi_box_client.exceptions import (
    ClientConnectionError,
    CommandError,
    CrealityWifiBoxError,
    HttpResponseError,
    InvalidResponseError,
    RequestTimeoutError,
)

HTTP_INTERNAL_SERVER_ERROR = 500
TEST_ERROR_CODE = 42


def test_base_exception() -> None:
    """Test base exception."""
    exc = CrealityWifiBoxError("Test error")
    assert str(exc) == "Test error"
    assert isinstance(exc, Exception)


def test_connection_error() -> None:
    """Test ClientConnectionError."""
    exc = ClientConnectionError("Connection failed")
    assert str(exc) == "Connection failed"
    assert isinstance(exc, CrealityWifiBoxError)


def test_http_response_error() -> None:
    """Test HttpResponseError attributes and pickle round-trip."""
    exc = HttpResponseError(HTTP_INTERNAL_SERVER_ERROR, "HTTP 500 Internal Server Error")
    assert exc.status == HTTP_INTERNAL_SERVER_ERROR
    assert str(exc) == "HTTP 500 Internal Server Error"
    assert isinstance(exc, ClientConnectionError)
    assert isinstance(exc, CrealityWifiBoxError)

    unpickled = pickle.loads(pickle.dumps(exc))  # noqa: S301
    assert isinstance(unpickled, HttpResponseError)
    assert unpickled.status == HTTP_INTERNAL_SERVER_ERROR
    assert str(unpickled) == "HTTP 500 Internal Server Error"


def test_timeout_error() -> None:
    """Test RequestTimeoutError."""
    exc = RequestTimeoutError("Request timed out")
    assert str(exc) == "Request timed out"
    assert isinstance(exc, CrealityWifiBoxError)


def test_invalid_response_error() -> None:
    """Test InvalidResponseError."""
    exc = InvalidResponseError("Invalid JSON")
    assert str(exc) == "Invalid JSON"
    assert isinstance(exc, CrealityWifiBoxError)


def test_command_error() -> None:
    """Test CommandError with default and explicit error_code plus pickling."""
    exc_default = CommandError("Command failed")
    assert str(exc_default) == "Command failed"
    assert exc_default.error_code is None
    assert isinstance(exc_default, CrealityWifiBoxError)

    exc_coded = CommandError("Command failed (error code: 42)", error_code=TEST_ERROR_CODE)
    assert exc_coded.error_code == TEST_ERROR_CODE
    assert str(exc_coded) == "Command failed (error code: 42)"

    unpickled = pickle.loads(pickle.dumps(exc_coded))  # noqa: S301
    assert isinstance(unpickled, CommandError)
    assert unpickled.error_code == TEST_ERROR_CODE
    assert str(unpickled) == "Command failed (error code: 42)"

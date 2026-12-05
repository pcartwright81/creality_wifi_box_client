"""Tests for the Creality Wifi Box Client."""

import asyncio
from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from yarl import URL

from creality_wifi_box_client.box_info import BoxInfo
from creality_wifi_box_client.creality_wifi_box_client import (
    MAX_RESPONSE_BYTES,
    CrealityWifiBoxClient,
)
from creality_wifi_box_client.exceptions import (
    ClientConnectionError,
    CommandError,
    HttpResponseError,
    InvalidResponseError,
    RequestTimeoutError,
)

HTTP_INTERNAL_SERVER_ERROR = 500
TEST_NOZZLE_TEMP = 205.5


def _make_mock_response(body: bytes, status: int = 200) -> MagicMock:
    """Create a realistic mock aiohttp.ClientResponse without unawaited coroutines."""
    response = MagicMock(spec=aiohttp.ClientResponse)
    response.status = status
    response.raise_for_status = MagicMock()
    response.content = MagicMock()
    response.content.read = AsyncMock(return_value=body)
    return response


def _attach_response(mock_session: MagicMock, response: MagicMock) -> None:
    """Attach a mock response to mock_session.get() async context manager."""
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=response)
    cm.__aexit__ = AsyncMock(return_value=None)
    mock_session.get.return_value = cm


@pytest.fixture
def client() -> CrealityWifiBoxClient:
    """Create a client instance for testing."""
    return CrealityWifiBoxClient("192.168.1.100", 8080)


@pytest.fixture
def mock_session() -> Iterator[MagicMock]:
    """Mock the aiohttp ClientSession."""
    session = MagicMock(spec=aiohttp.ClientSession)
    session.closed = False
    session.close = AsyncMock()
    with patch("aiohttp.ClientSession", return_value=session), patch("aiohttp.TCPConnector"):
        yield session


def test_init_valid_hosts() -> None:
    """Test initialization with IPv4, IPv6, and hostname."""
    ipv4_client = CrealityWifiBoxClient("1.2.3.4", 1234)
    assert ipv4_client.base_url == "http://1.2.3.4:1234/protocal.csp"

    ipv6_client = CrealityWifiBoxClient("::1", 8080)
    assert ipv6_client.base_url == "http://[::1]:8080/protocal.csp"

    host_client = CrealityWifiBoxClient("creality-box.local", 8080, timeout=2.5)
    assert host_client.base_url == "http://creality-box.local:8080/protocal.csp"


@pytest.mark.parametrize(
    "bad_host",
    [
        "",
        "   ",
        "192.168.1.1/admin",
        "192.168.1.1#frag",
        "192.168.1.1?query=1",
        "user:pass@192.168.1.1",
        "http://192.168.1.1",
        "192.168.1.1 80",
        "-badhost",
    ],
)
def test_init_invalid_host_rejected(bad_host: str) -> None:
    """Test URL injection and malformed hosts are rejected."""
    with pytest.raises(ValueError, match="Invalid"):
        CrealityWifiBoxClient(bad_host, 8080)


@pytest.mark.parametrize("bad_port", [0, -1, 65536, True, False])
def test_init_invalid_port_rejected(bad_port: int) -> None:
    """Test out-of-range and boolean ports are rejected."""
    with pytest.raises(ValueError, match="box_port"):
        CrealityWifiBoxClient("192.168.1.100", bad_port)


@pytest.mark.parametrize("bad_timeout", [0, -5, float("inf"), float("nan"), True])
def test_init_invalid_timeout_rejected(bad_timeout: float) -> None:
    """Test non-positive, non-finite, and boolean timeouts are rejected."""
    with pytest.raises(ValueError, match="timeout"):
        CrealityWifiBoxClient("192.168.1.100", 8080, timeout=bad_timeout)


@pytest.mark.asyncio
async def test_context_manager(mock_session: MagicMock) -> None:
    """Test the async context manager closes owned sessions."""
    async with CrealityWifiBoxClient("1.2.3.4", 1234):
        pass

    mock_session.close.assert_called_once()


@pytest.mark.asyncio
async def test_injected_session_not_closed() -> None:
    """Test injected external sessions are reused and never closed by the client."""
    external_session = MagicMock(spec=aiohttp.ClientSession)
    external_session.closed = False
    external_session.close = AsyncMock()
    _attach_response(external_session, _make_mock_response(b'{"model": "Ender-3"}'))

    async with CrealityWifiBoxClient("192.168.1.100", 8080, session=external_session) as client:
        info = await client.get_info()
        assert info.model == "Ender-3"

    external_session.close.assert_not_called()


@pytest.mark.asyncio
async def test_injected_closed_session_raises() -> None:
    """Test using a closed injected session raises ClientConnectionError."""
    external_session = MagicMock(spec=aiohttp.ClientSession)
    external_session.closed = True
    client = CrealityWifiBoxClient("192.168.1.100", 8080, session=external_session)

    with pytest.raises(ClientConnectionError, match=r"Injected aiohttp\.ClientSession is closed"):
        await client.get_info()


@pytest.mark.asyncio
async def test_get_info_success(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test successful get_info call parses real BoxInfo end-to-end."""
    payload = b'{"model": "Ender-3", "nozzleTemp": 205.5, "wifipasswd": "secret", "ConsumablesLen": "", "error": 0}'
    _attach_response(mock_session, _make_mock_response(payload))

    info = await client.get_info()

    assert isinstance(info, BoxInfo)
    assert info.model == "Ender-3"
    assert info.nozzle_temp == TEST_NOZZLE_TEMP
    assert info.consumables_len == 0
    assert info.wifipasswd.get_secret_value() == "secret"
    assert "secret" not in repr(info)

    mock_session.get.assert_called_once()
    args, kwargs = mock_session.get.call_args
    assert args[0] == URL("http://192.168.1.100:8080/protocal.csp")
    assert kwargs["params"] == {"fname": "Info", "opt": "main", "function": "get"}
    assert kwargs["allow_redirects"] is False


@pytest.mark.asyncio
async def test_get_info_asyncio_timeout(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test get_info handles built-in TimeoutError raised by aiohttp.ClientTimeout."""
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(side_effect=TimeoutError())
    cm.__aexit__ = AsyncMock(return_value=None)
    mock_session.get.return_value = cm

    with pytest.raises(RequestTimeoutError, match="timed out"):
        await client.get_info()


@pytest.mark.asyncio
async def test_get_info_server_timeout(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test get_info handles aiohttp.ServerTimeoutError."""
    mock_session.get.side_effect = aiohttp.ServerTimeoutError()

    with pytest.raises(RequestTimeoutError, match="timed out"):
        await client.get_info()


@pytest.mark.asyncio
async def test_get_info_connection_error(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test get_info connection error."""
    mock_session.get.side_effect = aiohttp.ClientConnectionError("Connection refused")

    with pytest.raises(ClientConnectionError, match="Failed to connect to WiFi Box"):
        await client.get_info()


@pytest.mark.asyncio
async def test_get_info_payload_error(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test get_info handles truncated or corrupted HTTP payload."""
    response = _make_mock_response(b"")
    response.content.read = AsyncMock(side_effect=aiohttp.ClientPayloadError("Truncated"))
    _attach_response(mock_session, response)

    with pytest.raises(InvalidResponseError, match="Corrupted or incomplete response"):
        await client.get_info()


@pytest.mark.asyncio
async def test_get_info_oversized_response(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test responses exceeding MAX_RESPONSE_BYTES are rejected."""
    _attach_response(mock_session, _make_mock_response(b"x" * (MAX_RESPONSE_BYTES + 1)))

    with pytest.raises(InvalidResponseError, match="exceeded maximum allowed size"):
        await client.get_info()


@pytest.mark.asyncio
async def test_get_info_invalid_json(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test get_info with invalid JSON response."""
    _attach_response(mock_session, _make_mock_response(b"Not JSON"))

    with pytest.raises(InvalidResponseError, match="Invalid response from WiFi Box"):
        await client.get_info()


@pytest.mark.asyncio
async def test_get_info_http_error(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test get_info raises HttpResponseError when raise_for_status fails."""
    response = _make_mock_response(b"Internal Error", status=HTTP_INTERNAL_SERVER_ERROR)
    response.raise_for_status.side_effect = aiohttp.ClientResponseError(
        request_info=MagicMock(),
        history=(),
        status=HTTP_INTERNAL_SERVER_ERROR,
        message="Internal Error",
    )
    _attach_response(mock_session, response)

    with pytest.raises(HttpResponseError, match="HTTP error during 'get_info'") as exc_info:
        await client.get_info()
    assert exc_info.value.status == HTTP_INTERNAL_SERVER_ERROR
    assert isinstance(exc_info.value, ClientConnectionError)


@pytest.mark.parametrize("payload", [b'{"error": 0}', b'{"error": "0"}', b'{"error": false}'])
@pytest.mark.asyncio
async def test_pause_print_success(
    client: CrealityWifiBoxClient,
    mock_session: MagicMock,
    payload: bytes,
) -> None:
    """Test successful pause_print across accepted zero/false error representations."""
    _attach_response(mock_session, _make_mock_response(payload))

    await client.pause_print()

    _, kwargs = mock_session.get.call_args
    assert kwargs["params"] == {"fname": "net", "opt": "iot_conf", "function": "set", "pause": "1"}
    assert kwargs["allow_redirects"] is False


@pytest.mark.parametrize("payload", [b'{"error": 1}', b'{"error": "1"}', b'{"error": true}'])
@pytest.mark.asyncio
async def test_send_command_failure(
    client: CrealityWifiBoxClient,
    mock_session: MagicMock,
    payload: bytes,
) -> None:
    """Test command failure when error code is non-zero or true."""
    _attach_response(mock_session, _make_mock_response(payload))

    with pytest.raises(CommandError, match="Command 'pause print' failed"):
        await client.pause_print()


@pytest.mark.asyncio
async def test_send_command_timeout(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test command timeout."""
    mock_session.get.side_effect = TimeoutError()

    with pytest.raises(RequestTimeoutError, match="Request 'pause print' to WiFi Box timed out"):
        await client.pause_print()


@pytest.mark.asyncio
async def test_send_command_connection_error(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test command connection error."""
    mock_session.get.side_effect = aiohttp.ClientConnectionError("Fail")

    with pytest.raises(ClientConnectionError, match="Failed to connect to WiFi Box"):
        await client.pause_print()


@pytest.mark.parametrize(
    "bad_payload",
    [
        b"Bad JSON",
        b"\xff\xfe",
        b"null",
        b"[]",
        b'"ok"',
        b"{}",
        b'{"error": null}',
        b'{"error": "not-a-number"}',
        b'{"error": []}',
    ],
)
@pytest.mark.asyncio
async def test_send_command_invalid_responses(
    client: CrealityWifiBoxClient,
    mock_session: MagicMock,
    bad_payload: bytes,
) -> None:
    """Test malformed, non-object, or missing-key command payloads raise InvalidResponseError."""
    _attach_response(mock_session, _make_mock_response(bad_payload))

    with pytest.raises(InvalidResponseError):
        await client.pause_print()


@pytest.mark.asyncio
async def test_resume_print_success(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test successful resume_print."""
    _attach_response(mock_session, _make_mock_response(b'{"error": 0}'))

    await client.resume_print()

    _, kwargs = mock_session.get.call_args
    assert kwargs["params"] == {"fname": "net", "opt": "iot_conf", "function": "set", "pause": "0"}


@pytest.mark.asyncio
async def test_stop_print_success(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test successful stop_print."""
    _attach_response(mock_session, _make_mock_response(b'{"error": 0}'))

    await client.stop_print()

    _, kwargs = mock_session.get.call_args
    assert kwargs["params"] == {"fname": "net", "opt": "iot_conf", "function": "set", "stop": "1"}


@pytest.mark.asyncio
async def test_send_command_http_error(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test command HTTP error raises HttpResponseError."""
    response = _make_mock_response(b"Internal Error", status=HTTP_INTERNAL_SERVER_ERROR)
    response.raise_for_status.side_effect = aiohttp.ClientResponseError(
        request_info=MagicMock(),
        history=(),
        status=HTTP_INTERNAL_SERVER_ERROR,
        message="Internal Error",
    )
    _attach_response(mock_session, response)

    with pytest.raises(HttpResponseError, match="HTTP error during 'pause print'") as exc_info:
        await client.pause_print()
    assert exc_info.value.status == HTTP_INTERNAL_SERVER_ERROR


@pytest.mark.asyncio
async def test_session_reuse(client: CrealityWifiBoxClient) -> None:
    """Test session reuse across multiple requests."""
    mock_instance = MagicMock(spec=aiohttp.ClientSession)
    mock_instance.closed = False
    _attach_response(mock_instance, _make_mock_response(b'{"model": "test"}'))

    with patch("aiohttp.ClientSession", return_value=mock_instance) as mock_cls, patch("aiohttp.TCPConnector"):
        await client.get_info()
        await client.get_info()

        assert mock_cls.call_count == 1


@pytest.mark.asyncio
async def test_close_no_session(client: CrealityWifiBoxClient) -> None:
    """Test close when no session exists."""
    await client.close()


@pytest.mark.asyncio
async def test_close_closed_session(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test close when session is already closed."""
    _attach_response(mock_session, _make_mock_response(b"{}"))
    await client.get_info()

    mock_session.closed = True
    await client.close()
    mock_session.close.assert_not_called()


@pytest.mark.asyncio
async def test_concurrent_close_and_request_does_not_orphan_session(client: CrealityWifiBoxClient) -> None:
    """Test closing while a concurrent request starts does not overwrite the new session."""
    close_started = asyncio.Event()
    allow_close_finish = asyncio.Event()

    session_one = MagicMock(spec=aiohttp.ClientSession)
    session_one.closed = False
    _attach_response(session_one, _make_mock_response(b'{"model": "s1"}'))

    async def slow_close() -> None:
        session_one.closed = True
        close_started.set()
        await allow_close_finish.wait()

    session_one.close = AsyncMock(side_effect=slow_close)

    session_two = MagicMock(spec=aiohttp.ClientSession)
    session_two.closed = False
    session_two.close = AsyncMock()
    _attach_response(session_two, _make_mock_response(b'{"model": "s2"}'))

    with patch("aiohttp.ClientSession", side_effect=[session_one, session_two]), patch("aiohttp.TCPConnector"):
        await client.get_info()

        close_task = asyncio.create_task(client.close())
        await close_started.wait()

        info = await client.get_info()
        assert info.model == "s2"

        allow_close_finish.set()
        await close_task

        await client.close()
        session_two.close.assert_called_once()

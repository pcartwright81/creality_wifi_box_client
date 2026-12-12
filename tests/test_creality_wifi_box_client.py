"""Tests for the Creality Wifi Box Client."""

import asyncio
import socket
from collections.abc import Iterator
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from aiohttp import web
from yarl import URL

from creality_wifi_box_client.box_info import BoxInfo
from creality_wifi_box_client.creality_wifi_box_client import (
    MAX_ERROR_DETAIL_LENGTH,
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

HTTP_FOUND = 302
HTTP_INTERNAL_SERVER_ERROR = 500
TEST_NOZZLE_TEMP = 205.5
TEST_CUSTOM_TIMEOUT = 2.5
TEST_COMMAND_ERROR_CODE = 7


def _make_mock_response(
    body: bytes,
    status: int = 200,
    *,
    reason: str | None = "OK",
    content_length: int | None = None,
) -> MagicMock:
    """Create a realistic mock aiohttp.ClientResponse supporting incremental reads."""
    response = MagicMock(spec=aiohttp.ClientResponse)
    response.status = status
    response.reason = reason
    response.content_length = content_length
    response.raise_for_status = MagicMock()

    offset = 0

    async def _read(n: int = -1) -> bytes:
        nonlocal offset
        if offset >= len(body):
            return b""
        end = len(body) if n < 0 else offset + n
        chunk = body[offset:end]
        offset = end
        return chunk

    response.content = MagicMock()
    response.content.read = AsyncMock(side_effect=_read)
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
    """Test initialization with IPv4, IPv6, hostname, properties, and repr."""
    ipv4_client = CrealityWifiBoxClient("1.2.3.4", 1234)
    assert ipv4_client.base_url == "http://1.2.3.4:1234/protocal.csp"
    assert repr(ipv4_client) == "CrealityWifiBoxClient(base_url='http://1.2.3.4:1234/protocal.csp', timeout=30.0)"

    ipv6_client = CrealityWifiBoxClient("0:0:0:0:0:0:0:1", 8080)
    assert ipv6_client.base_url == "http://[::1]:8080/protocal.csp"

    host_client = CrealityWifiBoxClient("creality-box.local", 8080, timeout=TEST_CUSTOM_TIMEOUT)
    assert host_client.base_url == "http://creality-box.local:8080/protocal.csp"
    assert host_client.timeout == TEST_CUSTOM_TIMEOUT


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
        "fe80::1%eth0",
        "fe80::1%eth0?x=1",
        "999.999.999.999",
        "0177.0.0.1",
        "2130706433",
        "127.1",
        cast("str", 12345),
    ],
)
def test_init_invalid_host_rejected(bad_host: str) -> None:
    """Test URL injection, zone-ID IPv6, numeric-TLD bypasses, and malformed hosts are rejected."""
    with pytest.raises(ValueError, match="Invalid"):
        CrealityWifiBoxClient(bad_host, 8080)


@pytest.mark.parametrize("bad_port", [0, -1, 65536, True, False, cast("int", 8080.5), cast("int", "8080")])
def test_init_invalid_port_rejected(bad_port: int) -> None:
    """Test out-of-range, float, string, and boolean ports are rejected."""
    with pytest.raises(ValueError, match="box_port"):
        CrealityWifiBoxClient("192.168.1.100", bad_port)


@pytest.mark.parametrize(
    "bad_timeout",
    [0, -5, float("inf"), float("nan"), True, cast("float", "30"), cast("float", None)],
)
def test_init_invalid_timeout_rejected(bad_timeout: float) -> None:
    """Test non-positive, non-finite, non-numeric, and boolean timeouts are rejected."""
    with pytest.raises(ValueError, match="timeout"):
        CrealityWifiBoxClient("192.168.1.100", 8080, timeout=bad_timeout)


def test_init_invalid_session_rejected() -> None:
    """Test non-ClientSession objects passed as session raise TypeError."""
    with pytest.raises(TypeError, match=r"session must be an aiohttp\.ClientSession or None"):
        CrealityWifiBoxClient("192.168.1.100", 8080, session=cast("aiohttp.ClientSession", "not-a-session"))


@pytest.mark.asyncio
async def test_context_manager(mock_session: MagicMock) -> None:
    """Test the async context manager closes owned sessions."""
    async with CrealityWifiBoxClient("1.2.3.4", 1234):
        pass

    mock_session.close.assert_called_once()


@pytest.mark.asyncio
async def test_session_init_failure_closes_connector(client: CrealityWifiBoxClient) -> None:
    """Test connector is closed if aiohttp.ClientSession initialization fails."""
    mock_connector = MagicMock(spec=aiohttp.TCPConnector)
    mock_connector.close = AsyncMock()

    with (
        patch("aiohttp.TCPConnector", return_value=mock_connector),
        patch("aiohttp.ClientSession", side_effect=RuntimeError("session init boom")),
        pytest.raises(RuntimeError, match="session init boom"),
    ):
        await client.get_info()

    mock_connector.close.assert_awaited_once()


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
async def test_get_info_multi_chunk_real_stream_reader(
    client: CrealityWifiBoxClient,
    mock_session: MagicMock,
) -> None:
    """Test _read_bounded assembles delayed multi-chunk TCP/HTTP streams without truncation."""
    loop = asyncio.get_running_loop()
    protocol = aiohttp.base_protocol.BaseProtocol(loop)
    protocol.connection_made(MagicMock())
    stream = aiohttp.StreamReader(protocol, 2**16, loop=loop)
    stream.feed_data(b'{"model": ')

    async def _feed_remaining() -> None:
        await asyncio.sleep(0.01)
        stream.feed_data(b'"Ender-3", "nozzleTemp": 205.5}')
        stream.feed_eof()

    response = MagicMock(spec=aiohttp.ClientResponse)
    response.status = 200
    response.reason = "OK"
    response.content_length = None
    response.raise_for_status = MagicMock()
    response.content = stream
    _attach_response(mock_session, response)

    feeder = asyncio.create_task(_feed_remaining())
    info = await client.get_info()
    await feeder

    assert info.model == "Ender-3"
    assert info.nozzle_temp == TEST_NOZZLE_TEMP


@pytest.mark.asyncio
async def test_end_to_end_chunked_http_server() -> None:
    """Test real aiohttp TCP transport against a chunked HTTP/1.1 server on loopback."""

    async def handle_protocol(request: web.Request) -> web.StreamResponse:
        if request.query.get("fname") == "Info":
            resp = web.StreamResponse(status=200, headers={"Content-Type": "application/json"})
            await resp.prepare(request)
            await resp.write(b'{"model": "K1", ')
            await asyncio.sleep(0.01)
            await resp.write(b'"nozzleTemp": 205.5, "error": 0}')
            await resp.write_eof()
            return resp
        if request.query.get("stop") == "1":
            return web.Response(status=HTTP_FOUND, headers={"Location": "/login"})
        return web.json_response({"error": 0})

    app = web.Application()
    app.router.add_get("/protocal.csp", handle_protocol)
    runner = web.AppRunner(app)
    await runner.setup()

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    site = web.SockSite(runner, sock)
    await site.start()
    try:
        async with CrealityWifiBoxClient("127.0.0.1", port, timeout=5.0) as client:
            info = await client.get_info()
            assert info.model == "K1"
            assert info.nozzle_temp == TEST_NOZZLE_TEMP
            await client.pause_print()
            with pytest.raises(HttpResponseError) as exc_info:
                await client.stop_print()
            assert exc_info.value.status == HTTP_FOUND
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_get_info_exact_max_response_bytes_allowed(
    client: CrealityWifiBoxClient,
    mock_session: MagicMock,
) -> None:
    """Test a response of exactly MAX_RESPONSE_BYTES is accepted."""
    prefix = b'{"model":"'
    suffix = b'"}'
    model_value = "a" * (MAX_RESPONSE_BYTES - len(prefix) - len(suffix))
    payload = prefix + model_value.encode("ascii") + suffix
    assert len(payload) == MAX_RESPONSE_BYTES

    _attach_response(mock_session, _make_mock_response(payload, content_length=MAX_RESPONSE_BYTES))

    info = await client.get_info()
    assert info.model == model_value


@pytest.mark.asyncio
async def test_get_info_oversized_content_length_rejected_before_read(
    client: CrealityWifiBoxClient,
    mock_session: MagicMock,
) -> None:
    """Test responses declaring Content-Length > MAX_RESPONSE_BYTES are rejected before reading."""
    response = _make_mock_response(b"{}", content_length=MAX_RESPONSE_BYTES + 1)
    _attach_response(mock_session, response)

    with pytest.raises(InvalidResponseError, match="exceeded maximum allowed size"):
        await client.get_info()

    response.content.read.assert_not_called()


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
    """Test responses exceeding MAX_RESPONSE_BYTES are rejected during streaming."""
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
async def test_get_info_validation_error_does_not_leak_secrets(
    client: CrealityWifiBoxClient,
    mock_session: MagicMock,
) -> None:
    """Test Pydantic ValidationError formatting omits raw secret values and suppresses raw cause."""
    _attach_response(mock_session, _make_mock_response(b'["wifipasswd", "SuperSecretWifiPass123"]'))

    with pytest.raises(InvalidResponseError) as exc_info:
        await client.get_info()

    assert "SuperSecretWifiPass123" not in str(exc_info.value)
    assert exc_info.value.__cause__ is None

    _attach_response(mock_session, _make_mock_response(b'{"wifipasswd": 987654321}'))
    with pytest.raises(InvalidResponseError, match="wifipasswd") as field_exc:
        await client.get_info()
    assert "987654321" not in str(field_exc.value)


@pytest.mark.asyncio
async def test_get_info_http_error(client: CrealityWifiBoxClient, mock_session: MagicMock) -> None:
    """Test get_info raises HttpResponseError when raise_for_status fails and sanitizes control chars."""
    long_reason = "Internal\r\nInjected\x1b[31mError " + ("x" * (MAX_ERROR_DETAIL_LENGTH + 50))
    response = _make_mock_response(b"Internal Error", status=HTTP_INTERNAL_SERVER_ERROR)
    response.raise_for_status.side_effect = aiohttp.ClientResponseError(
        request_info=MagicMock(),
        history=(),
        status=HTTP_INTERNAL_SERVER_ERROR,
        message=long_reason,
    )
    _attach_response(mock_session, response)

    with pytest.raises(HttpResponseError, match="HTTP error during 'get_info'") as exc_info:
        await client.get_info()
    assert exc_info.value.status == HTTP_INTERNAL_SERVER_ERROR
    assert isinstance(exc_info.value, ClientConnectionError)
    assert "\r" not in str(exc_info.value)
    assert "\n" not in str(exc_info.value)
    assert "\x1b" not in str(exc_info.value)
    assert str(exc_info.value).endswith("...")


@pytest.mark.asyncio
async def test_get_info_redirect_raises_http_response_error(
    client: CrealityWifiBoxClient,
    mock_session: MagicMock,
) -> None:
    """Test 3xx redirect responses raise HttpResponseError when allow_redirects=False."""
    response = _make_mock_response(b"<html>Redirect</html>", status=HTTP_FOUND, reason="Found\r\nX-Test: 1")
    _attach_response(mock_session, response)

    with pytest.raises(HttpResponseError, match="HTTP error during 'get_info': 302") as exc_info:
        await client.get_info()
    assert exc_info.value.status == HTTP_FOUND
    assert "\r" not in str(exc_info.value)
    assert "\n" not in str(exc_info.value)


@pytest.mark.parametrize(
    "payload",
    [b'{"error": 0}', b'{"error": "0"}', b'{"error": "+0"}', b'{"error": "-0"}', b'{"error": false}'],
)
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


@pytest.mark.parametrize(
    ("payload", "expected_code"),
    [
        (b'{"error": 1}', 1),
        (b'{"error": "7"}', TEST_COMMAND_ERROR_CODE),
        (b'{"error": "-1"}', -1),
        (b'{"error": true}', None),
    ],
)
@pytest.mark.asyncio
async def test_send_command_failure(
    client: CrealityWifiBoxClient,
    mock_session: MagicMock,
    payload: bytes,
    expected_code: int | None,
) -> None:
    """Test command failure raises CommandError preserving error_code."""
    _attach_response(mock_session, _make_mock_response(payload))

    with pytest.raises(CommandError, match="Command 'pause print' failed") as exc_info:
        await client.pause_print()
    assert exc_info.value.error_code == expected_code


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
        b'{"error": "--1"}',
        b'{"error": "\\u00b2"}',
        b'{"error": "' + b"1" * 5000 + b'"}',
        b'{"error": ' + b"1" * 5000 + b"}",
        b'{"error": []}',
        b"[" * 100000 + b"]" * 100000,
    ],
)
@pytest.mark.asyncio
async def test_send_command_invalid_responses(
    client: CrealityWifiBoxClient,
    mock_session: MagicMock,
    bad_payload: bytes,
) -> None:
    """Test malformed, deeply nested, oversized-digit, or invalid command payloads raise InvalidResponseError."""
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
    """Test session reuse across multiple requests with DummyCookieJar."""
    mock_instance = MagicMock(spec=aiohttp.ClientSession)
    mock_instance.closed = False

    def _next_response(*_args: object, **_kwargs: object) -> MagicMock:
        cm = MagicMock()
        cm.__aenter__ = AsyncMock(return_value=_make_mock_response(b'{"model": "test"}'))
        cm.__aexit__ = AsyncMock(return_value=None)
        return cm

    mock_instance.get.side_effect = _next_response

    with patch("aiohttp.ClientSession", return_value=mock_instance) as mock_cls, patch("aiohttp.TCPConnector"):
        await client.get_info()
        await client.get_info()

        assert mock_cls.call_count == 1
        assert isinstance(mock_cls.call_args.kwargs["cookie_jar"], aiohttp.DummyCookieJar)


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

"""The real server process: OAuth sign-in with the official MCP client, over HTTP.

To test a server that is already running, such as the Docker one, set MCP_TEST_URL and
MCP_TEST_PASSWORD. It needs ALLOW_REGISTRATION=true.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx2
import pytest
from conftest import make_post
from mcp import Client
from mcp.client.oauth import BrowserAuth

PASSWORD = "correct horse battery"
# As in infra/main.bicep, plus the address these tests connect from.
AZURE_PROXIES = "127.0.0.1,100.64.0.0/10,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"


class OnePost(BaseHTTPRequestHandler):
    """Stands in for FxTwitter."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"code": 200, "status": make_post()}).encode())

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture(scope="module")
def fxtwitter_url() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), OnePost)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@contextmanager
def running_server(tmp_path: Path, *, port: int = 0, **settings: str) -> Iterator[str]:
    if not port:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    environment = {
        "PATH": os.environ["PATH"],
        "PUBLIC_URL": url,
        "PORT": str(port),
        "APPROVAL_PASSWORD": PASSWORD,
        "STATE_FILE": str(tmp_path / "oauth.json"),
        **settings,
    }
    process = subprocess.Popen([sys.executable, "-m", "fxtwitter_mcp.server"], env=environment)
    try:
        wait_until_healthy(url, process)
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)


def wait_until_healthy(url: str, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and process.poll() is None:
        try:
            # Any answer will do. It is 421 when PUBLIC_URL is another host.
            httpx2.get(f"{url}/health")
            return
        except httpx2.TransportError:
            time.sleep(0.1)
    raise RuntimeError("the server did not start")


async def read_a_post(url: str, auth: BrowserAuth) -> None:
    async with Client(f"{url}/mcp", auth=auth) as client:
        result = await client.call_tool("get_post", {"post": "https://x.com/jack/status/20"})
    assert not result.is_error
    assert result.structured_content is not None
    assert result.structured_content["text"] == "just setting up my twttr"


def browser(password: str, visited: list[str]) -> BrowserAuth:
    async def approve(start_url: str) -> None:
        async with httpx2.AsyncClient(follow_redirects=True) as http:
            page = await http.get(start_url)
            visited.append(page.url.path)
            origin = str(page.url.copy_with(raw_path=b"/")).rstrip("/")
            done = await http.post(
                page.url, data={"password": password}, headers={"Origin": origin}
            )
            assert done.status_code == 200, done.text

    return BrowserAuth("End-to-end test", open_url=approve)


async def test_official_client_signs_in_and_reads_a_post(
    tmp_path: Path, fxtwitter_url: str
) -> None:
    visited: list[str] = []
    if url := os.environ.get("MCP_TEST_URL"):
        password = os.environ["MCP_TEST_PASSWORD"]
        await read_a_post(url, browser(password, visited))
    else:
        with running_server(tmp_path, FXTWITTER_API_URL=fxtwitter_url) as url:
            await read_a_post(url, browser(PASSWORD, visited))
    assert visited == ["/approve"]


async def test_a_restart_does_not_disconnect_anyone(tmp_path: Path, fxtwitter_url: str) -> None:
    """Azure stops the server when nobody uses it, so this happens many times a day."""
    visited: list[str] = []
    auth = browser(PASSWORD, visited)
    with running_server(tmp_path, FXTWITTER_API_URL=fxtwitter_url) as url:
        await read_a_post(url, auth)
    port = int(url.rpartition(":")[2])
    with running_server(tmp_path, port=port, FXTWITTER_API_URL=fxtwitter_url):
        await read_a_post(url, auth)
    assert visited == ["/approve"], "the owner should be asked once"


def test_nothing_works_without_a_token(tmp_path: Path) -> None:
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    accept = {"Accept": "application/json, text/event-stream"}
    with running_server(tmp_path) as url:
        for headers in ({}, {"Authorization": "Bearer made-up"}):
            response = httpx2.post(f"{url}/mcp", json=call, headers={**accept, **headers})
            assert response.status_code == 401
            assert "resource_metadata" in response.headers["www-authenticate"]


def test_azure_settings(tmp_path: Path) -> None:
    """The settings in infra/main.bicep, where the server is behind a hostname and a proxy."""
    with running_server(
        tmp_path,
        PUBLIC_URL="https://fxtwitter-mcp.example.com",
        TRUSTED_PROXIES=AZURE_PROXIES,
        ALLOW_REGISTRATION="False",  # how Bicep writes it
    ) as url:
        # The health checks in infra/main.bicep have to name the public host too.
        public = {"Host": "fxtwitter-mcp.example.com"}
        assert httpx2.get(f"{url}/health", headers=public).status_code == 200
        assert httpx2.get(f"{url}/health", headers={"Host": "10.0.0.7:8000"}).status_code == 421
        assert httpx2.post(f"{url}/register", json={}, headers=public).status_code == 404


def test_made_up_addresses_do_not_get_around_the_password_limit(tmp_path: Path) -> None:
    with (
        running_server(tmp_path, TRUSTED_PROXIES=AZURE_PROXIES) as url,
        httpx2.Client(base_url=url) as http,
    ):
        client = {
            "redirect_uris": ["http://127.0.0.1/callback"],
            "token_endpoint_auth_method": "none",
        }
        request = {
            "response_type": "code",
            "client_id": http.post("/register", json=client).json()["client_id"],
            "redirect_uri": "http://127.0.0.1/callback",
            "code_challenge": "x" * 43,
            "code_challenge_method": "S256",
        }
        page = http.get("/authorize", params=request).headers["location"]

        def attempt(forwarded: str) -> int:
            headers = {"X-Forwarded-For": forwarded}
            return http.post(page, data={"password": "x"}, headers=headers).status_code

        # The caller made up the first address. Azure added the last one.
        same_caller = [attempt(f"192.0.2.{n}, 203.0.113.9") for n in range(7)]
        assert same_caller == [403] * 5 + [429] * 2
        assert attempt("203.0.113.10") == 403, "someone else is not locked out"

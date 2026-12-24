from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs

import pytest
import uvicorn

from tests.test_licence_search import postgres_search_client, search_postgres_url  # noqa: F401
from tests.schema_init import reset_public_schema


def test_search_page_route_and_entry_points(app_client):
    client, *_ = app_client
    response = client.get("/license-search")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert '<label for="query">' in response.text
    assert 'action="/license-search"' in response.text
    assert 'role="status"' in response.text
    assert "/license-search" not in client.get("/openapi.json").json()["paths"]
    assert '</license-search>; rel="search"' in client.get("/").headers["link"]
    assert "Search licences" in client.get("/api/v1/licenses/MIT/html").text


def _browser_executable() -> str | None:
    for candidate in (
        os.environ.get("CHROME_BIN"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        shutil.which("google-chrome"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


@pytest.fixture
def browser_postgres_client(search_postgres_url, request):
    reset_public_schema(search_postgres_url)
    return request.getfixturevalue("postgres_search_client")


@pytest.mark.parametrize("remove_next", [False, True], ids=["normal", "missing-next"])
def test_search_page_in_browser(browser_postgres_client, tmp_path, remove_next):
    node = shutil.which("node")
    chrome = _browser_executable()
    if not node or not chrome:
        pytest.skip("Node.js and Chrome/Chromium are required for browser verification")

    client, service = browser_postgres_client
    snapshot = service.cache._active_snapshot_dir()
    assert snapshot is not None
    list_path = snapshot / "licenses_list.json"
    payload = json.loads(list_path.read_text(encoding="utf-8"))
    payload["licenses"].append({"licenseId": "Apache-2.0", "name": "Apache License 2.0"})
    list_path.write_text(json.dumps(payload), encoding="utf-8")
    (snapshot / "Apache-2.0.json").write_text(
        json.dumps({"licenseId": "Apache-2.0", "name": "Apache License 2.0", "licenseText": "Apache terms"}),
        encoding="utf-8",
    )
    delayed_response = threading.Event()

    async def app_with_delayed_json(scope, receive, send):
        query = parse_qs(scope.get("query_string", b"").decode("ascii"))
        remove_pagination = remove_next and scope.get("path") == "/license-search" and query.get("q") == ["pages"]

        async def delayed_send(message):
            if (
                scope["type"] == "http"
                and scope["path"] == "/api/v1/licenses/https://example.test/custom/Local-1.0"
                and message["type"] == "http.response.body"
            ):
                delayed_response.set()
                await asyncio.sleep(0.5)
            if remove_pagination and message["type"] == "http.response.start":
                message = {**message, "headers": [(key, value) for key, value in message["headers"] if key.lower() != b"content-length"]}
            if remove_pagination and message["type"] == "http.response.body":
                message = {
                    **message,
                    "body": message.get("body", b"").replace(
                        b"</body>",
                        b"""<script>
                          const observer = new MutationObserver(() => {
                            if (document.querySelector("#status")?.textContent === "10050 matching licences found.") {
                              document.querySelector("#next")?.remove();
                              observer.disconnect();
                            }
                          });
                          observer.observe(document.querySelector("#status"), {childList: true, subtree: true});
                        </script></body>""",
                    ),
                }
            await send(message)

        await client.app(scope, receive, delayed_send)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app_with_delayed_json, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert server.started, "browser test server did not start"
            port = sock.getsockname()[1]
            script = Path(__file__).with_name("licence_search_browser.cjs")
            completed = subprocess.run(
                [node, str(script), chrome, f"http://127.0.0.1:{port}", str(tmp_path / "chrome-profile")],
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            if remove_next:
                assert completed.returncode != 0, "missing Next control must fail browser verification"
                assert "Timed out waiting for" in completed.stderr
                assert "10050 matching licences found." in completed.stderr
                assert '"next":null' in completed.stderr
            else:
                assert completed.returncode == 0, completed.stdout + completed.stderr
            assert delayed_response.is_set(), "browser did not request the delayed custom licence"
        finally:
            server.should_exit = True
            thread.join(timeout=15)
            assert not thread.is_alive(), "browser test server did not stop"


def test_overlapping_result_links_keep_spdx_and_custom_records_distinct(browser_postgres_client):
    client, _ = browser_postgres_client
    search = client.get("/api/v1/search/licenses", params={"q": "MIT"})
    assert search.status_code == 200
    spdx = next(item for item in search.json()["results"] if item["source"] == "spdx")
    custom = next(item for item in search.json()["results"] if item["source"] == "local-custom")
    spdx_response = client.get(spdx["href"])
    assert spdx_response.status_code == 200
    assert spdx_response.headers["content-type"].startswith("text/html")
    assert "MIT License" in spdx_response.text
    custom_response = client.get(custom["href"])
    assert custom_response.status_code == 200
    assert custom_response.headers["content-type"].startswith("application/json")
    assert custom_response.json()["canonicalId"] == custom["identifier"] == "https://example.test/custom/MIT"

    legacy = client.get("/api/v1/licenses/MIT")
    assert legacy.status_code == 200
    assert legacy.headers["content-type"].startswith("application/json")
    assert legacy.json()["canonicalId"] == custom["identifier"]
    alias = client.get("/api/v1/licenses/search")
    assert alias.status_code == 200
    assert alias.headers["content-type"].startswith("application/json")
    assert alias.json()["canonicalId"] == "https://example.test/custom/Local-1.0"

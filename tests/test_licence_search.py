from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import time
import uuid
from pathlib import Path
from urllib.parse import quote

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.license_facade_service.api.v1 import licenses as licenses_api
from src.license_facade_service.db.models.custom_licence import CustomLicence, CustomLicenceAlias, normalize_alias
from src.license_facade_service.db.session import Database
from src.license_facade_service.main import create_app
from src.license_facade_service.services.auth import AuthService
from src.license_facade_service.services.licenses import LicenseService, SPDXClient
from tests.schema_init import apply_schema_init_sql, reset_public_schema


def _seed_search_cache(base_dir: Path, licenses: list[dict], details: dict[str, dict] | None = None) -> None:
    snapshot_dir = base_dir / "resources" / "data" / "licenses" / "snapshots" / "search-test"
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    (snapshot_dir / "licenses_list.json").write_text(json.dumps({"licenses": licenses}), encoding="utf-8")
    (base_dir / "resources" / "data" / "licenses" / "current_snapshot.json").write_text(
        json.dumps({"snapshot": "search-test"}), encoding="utf-8"
    )
    for identifier, payload in (details or {}).items():
        (snapshot_dir / f"{identifier}.json").write_text(json.dumps(payload), encoding="utf-8")


class OfflineSpdxClient(SPDXClient):
    async def fetch_license_list(self) -> dict:
        raise AssertionError("licence search must not fetch SPDX data")

    async def fetch_license_details(self, license_id: str) -> dict:
        raise AssertionError("licence search must not fetch SPDX data")


@pytest.fixture
def search_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("BASE_DIR", str(Path(__file__).resolve().parents[1]))
    monkeypatch.setenv("URL_BASE", "https://example.test/api/v1/licenses")
    monkeypatch.setenv("FUSEKI_ENABLE", "false")
    monkeypatch.setenv("FEDERATION_ENABLED", "false")
    monkeypatch.setenv("OPENREL_ENABLED", "false")
    monkeypatch.delenv("CUSTOM_LICENCE_REGISTRATION_DATABASE_URL", raising=False)
    licenses = [
        {"licenseId": "MIT", "name": "MIT License", "isDeprecatedLicenseId": False},
        {"licenseId": "Apache-2.0", "name": "Apache License 2.0", "aliases": ["Apache2"]},
        {"licenseId": "CC-BY-4.0", "name": "Creative Commons Attribution 4.0 International"},
        {"licenseId": "Legacy-License", "name": "Legacy License", "isDeprecatedLicenseId": True},
    ]
    details = {
        "MIT": {
            "licenseId": "MIT",
            "name": "MIT License",
            "licenseText": "MIT terms",
            "licenseTextHtml": "<p>MIT terms</p>",
        }
    }
    _seed_search_cache(tmp_path, licenses, details)
    service = LicenseService(base_dir=tmp_path, spdx_client=OfflineSpdxClient())
    licenses_api._license_service = service
    licenses_api._auth_service = AuthService()
    with TestClient(create_app()) as client:
        yield client, service
    if service._custom_db is not None:
        service._custom_db.close()
    licenses_api._license_service = None


def _names(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [result["identifier"] for result in response.json()["results"]]


def test_search_ranks_identifiers_aliases_and_names(search_client):
    client, _ = search_client
    exact_identifier = client.get("/api/v1/search/licenses", params={"q": "MIT"})
    assert _names(exact_identifier) == ["MIT"]
    assert exact_identifier.json()["limit"] == 20
    assert exact_identifier.json()["offset"] == 0
    assert _names(client.get("/api/v1/search/licenses", params={"q": "Apache2"})) == ["Apache-2.0"]
    assert _names(client.get("/api/v1/search/licenses", params={"q": "Apache-"})) == ["Apache-2.0"]
    assert _names(client.get("/api/v1/search/licenses", params={"q": "Creative"})) == ["CC-BY-4.0"]
    assert _names(client.get("/api/v1/search/licenses", params={"q": "4.0"})) == ["CC-BY-4.0"]
    legacy = client.get("/api/v1/search/licenses", params={"q": "Legacy"}).json()["results"][0]
    assert legacy["isDeprecated"] is True
    assert legacy["source"] == "spdx"
    assert "scope" not in legacy
    assert exact_identifier.json()["sources"]["localCustom"] == "disabled"


def test_search_normalizes_unicode_and_whitespace_and_keeps_wildcards_literal(search_client):
    client, service = search_client
    path = service.cache._active_snapshot_dir() / "licenses_list.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["licenses"][1]["aliases"].append("Ａpache   Two")
    path.write_text(json.dumps(payload), encoding="utf-8")

    response = client.get("/api/v1/search/licenses", params={"q": "  Ａpache\t Two "})
    assert _names(response) == ["Apache-2.0"]
    assert response.json()["query"] == "Apache Two"
    assert _names(client.get("/api/v1/search/licenses", params={"q": "%_"})) == []


def test_search_paginates_deterministically_and_validates_bounds(search_client):
    client, _ = search_client
    first = client.get("/api/v1/search/licenses", params={"q": "License", "limit": 2})
    second = client.get("/api/v1/search/licenses", params={"q": "License", "limit": 2, "offset": 2})
    assert first.status_code == second.status_code == 200
    assert first.json()["total"] == 3
    assert _names(first) == ["Legacy-License", "Apache-2.0"]
    assert _names(second) == ["MIT"]

    invalid_params = (
        {"q": "x" * 201},
        {"q": "x", "limit": 0},
        {"q": "x", "limit": 51},
        {"q": "x", "offset": -1},
        {"q": "x", "offset": 10001},
        {},
    )
    for params in invalid_params:
        assert client.get("/api/v1/search/licenses", params=params).status_code == 422

    empty = client.get("/api/v1/search/licenses", params={"q": " \t "})
    assert empty.status_code == 200
    assert empty.json()["results"] == []
    assert empty.json()["total"] == 0


def test_search_links_to_spdx_html_lookup_and_openapi_declares_contract(search_client):
    client, _ = search_client
    response = client.get("/api/v1/search/licenses", params={"q": "MIT"})
    href = response.json()["results"][0]["href"]
    assert href == "/api/v1/spdx/licenses/MIT/html"
    record = client.get(href)
    assert record.status_code == 200
    assert record.headers["content-type"].startswith("text/html")
    assert "MIT License" in record.text

    operation = client.get("/openapi.json").json()["paths"]["/api/v1/search/licenses"]["get"]
    assert operation["parameters"]
    assert operation["responses"]["200"]
    schema_ref = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert schema_ref.endswith("/LicenceSearchResponse")


def test_spdx_html_requires_exact_snapshot_id_and_complete_snapshot(search_client):
    client, service = search_client
    service._custom_database_url = "******127.0.0.1:1/private-db"
    assert client.get("/api/v1/spdx/licenses/MIT/html").status_code == 200
    for identifier in ("mit", "Apache2", "Missing"):
        response = client.get(f"/api/v1/spdx/licenses/{identifier}/html")
        assert response.status_code == 404
        assert response.headers["content-type"].startswith("application/problem+json")

    missing_details = client.get("/api/v1/spdx/licenses/Apache-2.0/html")
    assert missing_details.status_code == 503
    assert missing_details.headers["content-type"].startswith("application/problem+json")
    service.cache.current_file.write_text("[]", encoding="utf-8")
    malformed = client.get("/api/v1/spdx/licenses/MIT/html")
    assert malformed.status_code == 503
    assert malformed.headers["content-type"].startswith("application/problem+json")
    service.cache.current_file.unlink()
    unavailable = client.get("/api/v1/spdx/licenses/MIT/html")
    assert unavailable.status_code == 503
    assert unavailable.headers["content-type"].startswith("application/problem+json")
    assert "snapshot" in unavailable.json()["detail"].lower()


def test_search_reports_unavailable_sources_without_exposing_connection_details(search_client):
    client, service = search_client
    service._custom_database_url = "postgresql+psycopg://private-user:private-password@127.0.0.1:1/private-db"
    unavailable_db = client.get("/api/v1/search/licenses", params={"q": "MIT"})
    assert unavailable_db.status_code == 503
    assert "private-password" not in unavailable_db.text
    assert "127.0.0.1" not in unavailable_db.text

    service._custom_database_url = None
    service.cache.current_file.unlink()
    unavailable_spdx = client.get("/api/v1/search/licenses", params={"q": "MIT"})
    assert unavailable_spdx.status_code == 503
    assert "snapshot" in unavailable_spdx.json()["detail"].lower()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def search_postgres_url():
    try:
        subprocess.run(["docker", "version"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("docker not available for PostgreSQL-backed licence search tests")
    port = _free_port()
    name = f"lfs-licence-search-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "--name",
            name,
            "-e",
            "POSTGRES_PASSWORD=postgres",
            "-e",
            "POSTGRES_USER=postgres",
            "-e",
            "POSTGRES_DB=licence_search",
            "-p",
            f"{port}:5432",
            "postgres:16-alpine",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"postgresql+psycopg://postgres:postgres@127.0.0.1:{port}/licence_search"
    raw_url = url.replace("+psycopg", "")
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                with psycopg.connect(raw_url):
                    break
            except psycopg.OperationalError:
                time.sleep(1)
        else:
            raise RuntimeError("PostgreSQL container did not become ready")
        apply_schema_init_sql(url)
        reset_public_schema(url)
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", name], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _insert_custom_licence(
    session: Session,
    *,
    identifier: str,
    scope: str,
    lifecycle: str,
    alias: str | None = None,
) -> None:
    record_id = uuid.uuid4()
    canonical_id = f"https://example.test/custom/{identifier}"
    licence = CustomLicence(
        id=record_id,
        authority_id="search-test-authority",
        requested_license_id=identifier,
        version="1.0",
        canonical_id=canonical_id,
        resolving_uuid=uuid.uuid4(),
        public_scope=scope,
        federation_status="pending" if scope == "federated" else "not_published",
        spdx_submission_status="ready_for_review" if scope == "spdx-submission" else "not_requested",
        lifecycle_status=lifecycle,
        name=f"Search Fixture {identifier}",
        license_text="Fixture licence terms",
        normalized_text_digest=hashlib.sha256(identifier.encode()).hexdigest(),
        spdx_jsonld={"name": f"Search Fixture {identifier}"},
        creator_role="admin",
    )
    session.add(licence)
    if alias is not None:
        session.add(
            CustomLicenceAlias(
                custom_licence_id=record_id,
                alias_type="legacy",
                alias=alias,
                normalized_alias=normalize_alias(alias),
            )
        )


@pytest.fixture
def postgres_search_client(search_postgres_url, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("BASE_DIR", str(Path(__file__).resolve().parents[1]))
    monkeypatch.setenv("URL_BASE", "https://example.test/api/v1/licenses")
    monkeypatch.setenv("FUSEKI_ENABLE", "false")
    monkeypatch.setenv("FEDERATION_ENABLED", "false")
    monkeypatch.setenv("OPENREL_ENABLED", "false")
    monkeypatch.setenv("CUSTOM_LICENCE_REGISTRATION_DATABASE_URL", search_postgres_url)
    _seed_search_cache(
        tmp_path,
        [{"licenseId": "MIT", "name": "MIT License", "isDeprecatedLicenseId": False}],
        {"MIT": {"licenseId": "MIT", "name": "MIT License", "licenseText": "MIT terms"}},
    )
    database = Database.from_url(search_postgres_url)
    with Session(database.engine) as session:
        _insert_custom_licence(session, identifier="Local-1.0", scope="local", lifecycle="registered", alias="Search")
        _insert_custom_licence(session, identifier="Federated-1.0", scope="federated", lifecycle="deprecated")
        _insert_custom_licence(session, identifier="Submission-1.0", scope="spdx-submission", lifecycle="registered")
        _insert_custom_licence(session, identifier="MIT", scope="local", lifecycle="registered")
        _insert_custom_licence(session, identifier="Withdrawn-1.0", scope="local", lifecycle="withdrawn")
        _insert_custom_licence(session, identifier="Tombstoned-1.0", scope="local", lifecycle="tombstoned")
        session.commit()
    database.close()

    service = LicenseService(base_dir=tmp_path, spdx_client=OfflineSpdxClient())
    licenses_api._license_service = service
    licenses_api._auth_service = AuthService()
    with TestClient(create_app()) as client:
        yield client, service
    if service._custom_db is not None:
        service._custom_db.close()
    licenses_api._license_service = None


def test_postgres_search_includes_public_scopes_excludes_hidden_and_links_alias(
    search_postgres_url,
    postgres_search_client,
):
    client, _ = postgres_search_client
    response = client.get("/api/v1/search/licenses", params={"q": "Fixture"})
    assert response.status_code == 200, response.text
    custom = [item for item in response.json()["results"] if item["source"] == "local-custom"]
    assert {item["scope"] for item in custom} == {"local", "federated", "spdx-submission"}
    assert {item["lifecycleStatus"] for item in custom} == {"registered", "deprecated"}
    assert any(item["isDeprecated"] for item in custom)
    assert all(item["identifier"] not in {"Withdrawn-1.0", "Tombstoned-1.0"} for item in custom)
    assert response.json()["sources"] == {"spdx": "available", "localCustom": "available"}

    search_alias = client.get("/api/v1/licenses/search")
    assert search_alias.status_code == 200, search_alias.text
    assert search_alias.headers["content-type"].startswith("application/json")
    assert search_alias.json()["requestedLicenseId"] == "Local-1.0"

    local_result = next(item for item in custom if item["identifier"].endswith("Local-1.0"))
    linked = client.get(local_result["href"])
    assert linked.status_code == 200, linked.text
    assert linked.headers["content-type"].startswith("application/json")
    assert linked.json()["canonicalId"] == local_result["identifier"]

    overlapping = client.get("/api/v1/search/licenses", params={"q": "MIT"})
    assert overlapping.status_code == 200
    assert {item["source"] for item in overlapping.json()["results"]} == {"spdx", "local-custom"}

    alias_match = client.get("/api/v1/search/licenses", params={"q": "Search"})
    alias_result = next(item for item in alias_match.json()["results"] if item["source"] == "local-custom")
    assert alias_result["identifier"].endswith("Local-1.0")
    assert alias_result["href"] == f"/api/v1/licenses/{quote(alias_result['identifier'], safe='')}"
    assert not alias_result["href"].endswith("/search")

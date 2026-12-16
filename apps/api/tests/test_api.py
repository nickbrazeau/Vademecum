"""The HTTP boundary: validation, status codes, cache headers, connections."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vademecum.api import deps


def make_pile(client: TestClient, **overrides: object) -> dict:
    payload = {"title": "Sepsis", "tier": "mid"} | overrides
    response = client.post("/api/piles", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_health_reports_the_schema_version_and_the_bind(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["schema_version"] >= 1
    assert body["loopback_only"] is True
    # Model turns exist now, and are reachable from Build and Grade. The flag
    # says the capability is wired, not that anything has been sent.
    assert body["model_calls_configured"] is True
    assert body["model_bridge_configured"] is True


def test_api_responses_are_never_cacheable(client: TestClient) -> None:
    for path in ("/api/health", "/api/today", "/api/piles", "/api/flags"):
        response = client.get(path)
        assert response.headers["cache-control"] == "no-store", path


def test_every_response_carries_a_correlation_id(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.headers["X-Correlation-Id"]


def test_pile_crud(client: TestClient) -> None:
    pile = make_pile(client, title="Antimicrobial stewardship", tier="high")
    assert client.get(f"/api/piles/{pile['id']}").json()["title"] == "Antimicrobial stewardship"

    patched = client.patch(f"/api/piles/{pile['id']}", json={"tier": "low"})
    assert patched.status_code == 200
    assert patched.json()["tier"] == "low"

    assert client.delete(f"/api/piles/{pile['id']}").status_code == 204
    assert client.get(f"/api/piles/{pile['id']}").status_code == 404


def test_unknown_records_are_404_with_a_readable_body(client: TestClient) -> None:
    response = client.get("/api/piles/pil_nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert response.json()["error"]["correlation_id"]


def test_pile_http_responses_preserve_source_counts_and_character_coverage(
    client: TestClient,
) -> None:
    pile = make_pile(client, title="Study methods", tier="mid")
    assert pile["confidence_label"] == "Medium"
    assert pile["source_count"] == pile["point_count"] == pile["question_count"] == 0
    assert pile["coverage"]["complete"] is False
    text = b"Attempt recall before reading the answer."
    upload = client.post(
        f"/api/piles/{pile['id']}/sources",
        files=[("files", ("study.txt", text, "text/plain"))],
        data={"confidence": "high"},
    )
    assert upload.status_code == 201, upload.text
    assert client.post(
        f"/api/piles/{pile['id']}/items", json={"title": "Recall note"}
    ).status_code == 201
    expected = client.get(f"/api/piles/{pile['id']}/build/status").json()["coverage"]
    responses = (
        client.get("/api/piles").json()[0],
        client.get(f"/api/piles/{pile['id']}").json(),
        client.patch(f"/api/piles/{pile['id']}", json={"title": "Updated study"}).json(),
    )
    for response in responses:
        assert response["source_count"] == response["item_count"] == 1
        assert response["point_count"] == response["question_count"] == 0
        assert response["coverage"]["chars_total"] == len(text)
        assert response["coverage"]["chars_covered"] == 0
        assert {key: response["coverage"][key] for key in expected} == expected


def test_an_unsupported_tier_is_rejected(client: TestClient) -> None:
    response = client.post("/api/piles", json={"title": "X", "tier": "urgent"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_blank_and_whitespace_only_titles_are_rejected(client: TestClient) -> None:
    for title in ("", "   ", "\n\t"):
        response = client.post("/api/piles", json={"title": title, "tier": "low"})
        assert response.status_code == 422, title


def test_unknown_fields_are_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/piles", json={"title": "X", "tier": "low", "sendToModel": True}
    )
    assert response.status_code == 422


def test_over_long_text_is_rejected(client: TestClient) -> None:
    response = client.post("/api/flags", json={"text": "x" * 4001})
    assert response.status_code == 422


def test_items_live_under_their_pile(client: TestClient) -> None:
    pile = make_pile(client)
    created = client.post(
        f"/api/piles/{pile['id']}/items",
        json={"title": "Lactate clearance", "body": "notes", "source": "Grand rounds"},
    )
    assert created.status_code == 201
    item = created.json()
    listed = client.get(f"/api/piles/{pile['id']}/items").json()
    assert [entry["id"] for entry in listed] == [item["id"]]
    assert client.delete(f"/api/items/{item['id']}").status_code == 204


def test_items_for_an_unknown_pile_are_404_not_an_empty_list(client: TestClient) -> None:
    assert client.get("/api/piles/pil_nope/items").status_code == 404


def test_a_flag_takes_one_field(client: TestClient) -> None:
    response = client.post("/api/flags", json={"text": "Had to check the 4T score"})
    assert response.status_code == 201
    flag = response.json()
    assert flag["status"] == "open"
    assert flag["topic"] is None


def test_flags_can_be_filtered_by_status(client: TestClient) -> None:
    open_flag = client.post("/api/flags", json={"text": "One"}).json()
    other = client.post("/api/flags", json={"text": "Two"}).json()
    client.patch(f"/api/flags/{other['id']}", json={"status": "addressed"})

    still_open = client.get("/api/flags", params={"status": "open"}).json()
    assert [flag["id"] for flag in still_open] == [open_flag["id"]]
    assert len(client.get("/api/flags").json()) == 2








def test_the_app_keeps_a_database_path_and_no_shared_connection(
    client: TestClient,
) -> None:
    """A sqlite3.Connection carries transaction state; it is not app state.

    FastAPI runs these synchronous endpoints on a thread pool. One connection
    on ``app.state`` would put two requests' transactions in the same place.
    """
    state = client.app.state  # type: ignore[attr-defined]
    assert isinstance(state.database_path, Path)
    assert state.database_path.name == "vademecum.sqlite3"
    assert not hasattr(state, "connection")


def test_every_request_opens_and_closes_its_own_connection(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[sqlite3.Connection] = []
    real_connect = deps.connect

    def spy(path: object) -> sqlite3.Connection:
        connection = real_connect(path)  # type: ignore[arg-type]
        opened.append(connection)
        return connection

    monkeypatch.setattr(deps, "connect", spy)

    assert client.get("/api/piles").status_code == 200
    assert client.post("/api/piles", json={"title": "A", "tier": "low"}).status_code == 201

    assert len(opened) == 2
    assert opened[0] is not opened[1]
    for connection in opened:
        with pytest.raises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")


def test_a_request_that_fails_still_closes_its_connection(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[sqlite3.Connection] = []
    real_connect = deps.connect

    def spy(path: object) -> sqlite3.Connection:
        connection = real_connect(path)  # type: ignore[arg-type]
        opened.append(connection)
        return connection

    monkeypatch.setattr(deps, "connect", spy)
    assert client.get("/api/piles/pil_nope").status_code == 404

    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError):
        opened[0].execute("SELECT 1")


def test_concurrent_writes_each_land_exactly_once(client: TestClient) -> None:
    """Eight overlapping writes, one row each, no interleaved transaction."""
    titles = [f"Pile {index}" for index in range(8)]

    def create(title: str) -> int:
        return client.post("/api/piles", json={"title": title, "tier": "mid"}).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(create, titles))

    assert statuses == [201] * 8
    listed = client.get("/api/piles").json()
    assert sorted(pile["title"] for pile in listed) == sorted(titles)

"""The first cloud-pilot slice: plans and explicit gap practice."""

from __future__ import annotations

import pytest

from fastapi.testclient import TestClient

from conftest import LOCAL_ORIGIN, refusing_factory
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.db import connect
from vademecum.storage.knowledge import add_document
from vademecum.tenancy import TOKEN_HEADER, StaticResolver


def test_resident_owns_plan_and_program_items_are_not_editable(client: TestClient) -> None:
    plan = client.get("/api/learning-plan")
    assert plan.status_code == 200
    assert plan.json()["items"] == []

    created = client.post(
        "/api/learning-plan/items",
        json={"title": "Review acid-base disorders", "description": "ABIM preparation"},
    )
    assert created.status_code == 201
    item = created.json()
    assert item["origin"] == "resident"

    updated = client.patch(
        f"/api/learning-plan/items/{item['id']}",
        json={"status": "completed"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "completed"

    connection = connect(client.app.state.database_path)
    try:
        connection.execute(
            "INSERT INTO resident_plan_items "
            "(id, plan_id, origin, title, description, status, created_at, updated_at) "
            "VALUES ('program_1', ?, 'program', 'Required rotation objective', '', 'active', '2026-01-01', '2026-01-01')",
            (plan.json()["id"],),
        )
        connection.commit()
    finally:
        connection.close()

    refused = client.patch(
        "/api/learning-plan/items/program_1",
        json={"status": "completed"},
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "program_item"


UNREAL = ("sometime after Easter", "2027-02-30", "2027-3-3", "20270303", "2027-W10-3", "03/03/2027")


def test_a_goal_has_a_real_date_or_none(client: TestClient) -> None:
    items = "/api/learning-plan/items"
    for value in UNREAL:
        refused = client.post(items, json={"title": "Review acid-base disorders", "due_on": value})
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "invalid_date"
        assert refused.json()["error"]["message"] == "Use the goal date in YYYY-MM-DD format."
    assert client.get("/api/learning-plan").json()["items"] == []
    assert client.post(items, json={"title": "No date yet", "due_on": ""}).json()["due_on"] is None
    goal = client.post(items, json={"title": "Review acid-base disorders", "description": "Read two reviews", "due_on": "2027-03-03"}).json()
    assert goal["due_on"] == "2027-03-03"
    change = lambda **fields: client.patch(f"{items}/{goal['id']}", json=fields)
    for value in UNREAL:
        assert change(due_on=value, title="Changed").status_code == 409
    # A change of something else leaves the date and the note alone.
    paused = change(status="paused", due_on=None).json()
    assert (paused["title"], paused["description"], paused["due_on"], paused["status"]) == (
        "Review acid-base disorders", "Read two reviews", "2027-03-03", "paused")
    assert change(due_on="2028-02-29").json()["due_on"] == "2028-02-29"
    emptied = change(due_on="", description="").json()
    assert (emptied["due_on"], emptied["description"], emptied["status"]) == (None, "", "paused")
    assert client.get("/api/learning-plan").json()["items"][1] == emptied


def test_practice_requires_an_explicit_open_flag_and_stores_only_outcome(client: TestClient) -> None:
    flag = client.post("/api/flags", json={"text": "Unsure how to interpret an anion gap"}).json()
    database = client.app.state.database_path
    before = connect(database)
    try:
        board_before = before.execute("SELECT COUNT(*) FROM board_questions").fetchone()[0]
        cards_before = before.execute("SELECT COUNT(*) FROM flashcards").fetchone()[0]
    finally:
        before.close()

    session = client.post(
        "/api/gap-sessions",
        json={"flag_id": flag["id"], "mode": "board_question"},
    )
    assert session.status_code == 201
    assert session.json()["status"] == "active"

    after_start = connect(database)
    try:
        assert after_start.execute("SELECT COUNT(*) FROM board_questions").fetchone()[0] == board_before
        assert after_start.execute("SELECT COUNT(*) FROM flashcards").fetchone()[0] == cards_before
        assert after_start.execute("SELECT COUNT(*) FROM gap_sessions").fetchone()[0] == 1
        assert after_start.execute("SELECT COUNT(*) FROM learning_events").fetchone()[0] == 0
    finally:
        after_start.close()

    outcome = client.post(
        f"/api/gap-sessions/{session.json()['id']}/outcome",
        json={"outcome": "partially_correct", "score": 60},
    )
    assert outcome.status_code == 201
    assert outcome.json()["event_type"] == "practice"

    addressed = client.patch(f"/api/flags/{flag['id']}", json={"status": "addressed"})
    assert addressed.status_code == 200
    refused = client.post(
        "/api/gap-sessions",
        json={"flag_id": flag["id"], "mode": "flashcard"},
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "flag_not_open"


def test_outcomes_and_board_scores_are_durable(client: TestClient) -> None:
    score = client.post(
        "/api/board-scores",
        json={"exam_name": "ABIM Practice Form", "score_value": 72, "score_label": "percentile", "taken_on": "2026-12-20"},
    )
    assert score.status_code == 201
    assert score.json()["score_value"] == 72

    listed = client.get("/api/board-scores")
    assert listed.status_code == 200
    assert listed.json()[0]["exam_name"] == "ABIM Practice Form"

    for value in UNREAL:
        refused = client.post("/api/board-scores", json={"exam_name": "ITE", "score_value": 72, "taken_on": value})
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "invalid_date"
        assert refused.json()["error"]["message"] == "Use the exam date in YYYY-MM-DD format."
    assert client.get("/api/board-scores").json() == listed.json()
    undated = client.post("/api/board-scores", json={"exam_name": "ITE", "score_value": 72, "taken_on": ""})
    assert undated.status_code == 201 and undated.json()["taken_on"] is None


def test_common_knowledge_is_indexed_once_and_searchable(client: TestClient) -> None:
    common = connect(client.app.state.common_database_path)
    try:
        document_id = add_document(
            common,
            site_id=client.app.state.settings.site_id,
            title="Open acid-base teaching note",
            source_kind="guideline",
            license="open_license",
            chunks=[("p. 1", "An elevated anion gap suggests unmeasured anions.")],
        )
    finally:
        common.close()

    result = client.get("/api/knowledge/search", params={"q": "anion gap"})
    assert result.status_code == 200
    assert result.json()[0]["document_id"] == document_id
    assert "unmeasured anions" in result.json()[0]["snippet"]


def test_common_knowledge_rejects_unlicensed_material(client: TestClient) -> None:
    common = connect(client.app.state.common_database_path)
    try:
        with pytest.raises(ValueError):
            add_document(
                common,
                site_id=client.app.state.settings.site_id,
                title="Unapproved source",
                source_kind="review",
                license="copyrighted",
                chunks=[("p. 1", "This material is not allowed in the pilot.")],
            )
    finally:
        common.close()


def test_arxive_lists_reviewed_topics_only_after_open_gaps_are_cleared(client: TestClient) -> None:
    connection = connect(client.app.state.database_path)
    try:
        connection.execute(
            "INSERT INTO encyclopedia_entries "
            "(id, topic, title, specialty_id, status, created_at, updated_at) "
            "VALUES ('ency_1', 'acid-base', 'Acid-base disorders', 'nephrology', 'current', '2026-12-19', '2026-12-19')"
        )
        connection.execute(
            "INSERT INTO review_events (id, kind, ref_id, created_at) "
            "VALUES ('rev_1', 'page', 'ency_1', '2026-12-20T12:00:00Z')"
        )
        connection.execute(
            "INSERT INTO knowledge_gap_flags "
            "(id, text, topic, status, created_at, updated_at) "
            "VALUES ('flag_1', 'Still unsure', 'acid-base', 'open', '2026-12-20', '2026-12-20')"
        )
        connection.commit()
    finally:
        connection.close()

    assert client.get("/api/arxive").json()["entries"] == []

    connection = connect(client.app.state.database_path)
    try:
        connection.execute("UPDATE knowledge_gap_flags SET status = 'addressed' WHERE id = 'flag_1'")
        connection.commit()
    finally:
        connection.close()

    entries = client.get("/api/arxive").json()["entries"]
    assert entries[0]["title"] == "Acid-base disorders"
    assert entries[0]["review_count"] == 1


def test_resident_workspaces_are_isolated_while_common_knowledge_is_shared(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        host="127.0.0.1",
        port=8765,
        model_provider="host",
        tenancy="multi",
        sources_folder_enabled=False,
    )
    resolver = StaticResolver({"a-token": "resident_a", "b-token": "resident_b"})
    app = create_app(settings, transport_factory=refusing_factory(), token_resolver=resolver)
    with TestClient(app, base_url=LOCAL_ORIGIN) as multi:
        flag = multi.post(
            "/api/flags", json={"text": "A's explicit gap"}, headers={TOKEN_HEADER: "a-token"}
        ).json()
        assert multi.get("/api/flags", headers={TOKEN_HEADER: "b-token"}).json() == []
        assert multi.post(
            "/api/gap-sessions",
            json={"flag_id": flag["id"], "mode": "board_question"},
            headers={TOKEN_HEADER: "b-token"},
        ).status_code == 404

        common = connect(app.state.common_database_path)
        try:
            add_document(
                common,
                site_id=settings.site_id,
                title="Archived deck",
                source_kind="lecture",
                license="institution_owned",
                chunks=[("slide 1", "Shared renal teaching")],
            )
            add_document(
                common,
                site_id=settings.site_id,
                title="Shared site note",
                source_kind="note",
                license="institution_owned",
                chunks=[("Section 1", "Shared renal teaching")],
            )
        finally:
            common.close()
        hits = multi.get(
            "/api/knowledge/search", params={"q": "renal"}, headers={TOKEN_HEADER: "b-token"}
        ).json()
        assert [hit["title"] for hit in hits] == ["Shared site note"]

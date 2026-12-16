"""The whole vertical slice over HTTP: upload -> preview -> build -> Tutor -> grade.

Drives the real application with a fake turn runner and a fake provider. No
model call, no socket, no subprocess.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import LOCAL_ORIGIN, refusing_factory
from fake_model import FakeArticle, FakeProvider, ScriptedTurns
from vademecum.app import create_app
from vademecum.config import Settings

LECTURE = (
    "Septic shock: resuscitation targets.\n\n"
    "Serial lactate measurement guides resuscitation in septic shock. "
    "A fall of at least ten per cent within two hours is associated with "
    "improved survival in the cohorts reviewed here. Noradrenaline remains "
    "the first-line vasopressor for adults with septic shock.\n"
)
QUOTE = "Serial lactate measurement guides resuscitation in septic shock"
ABSTRACT = (
    "We studied resuscitation targets in septic shock across two centres. "
    "Serial lactate measurement guides resuscitation in septic shock and "
    "predicted mortality in this cohort of 412 adults admitted to intensive "
    "care with a vasopressor requirement, followed to ninety days."
)

SYNTHESIS = {
    "points": [
        {
            "claim": "Lactate clearance guides resuscitation in septic shock",
            "detail": "From the uploaded lecture.",
            "topics": ["septic shock"],
            "citations": [{"excerpt_id": "E1", "quote": QUOTE}],
            "unclear": False,
            "questions": [
                {
                    "prompt": "How is resuscitation guided in septic shock?",
                    "reference_answer": "By serial lactate measurement.",
                    "rubric": "Mentions serial lactate measurement.",
                    "citations": [{"excerpt_id": "E1", "quote": QUOTE}],
                }
            ],
        }
    ],
    "search_topics": ["septic shock"],
}
EVIDENCE = {
    "relation": "supports",
    "quote": "Serial lactate measurement guides resuscitation in septic shock",
    "reasoning": "The abstract states it.",
}
ASSESSMENT = {"verdict": "sound", "problems": [], "notes": ""}
GRADE = {
    "outcome": "partially_correct",
    "feedback": "You named the measurement but not the interval.",
    "strengths": "Correctly identified serial lactate.",
    "missing_or_unsafe": "No mention of the two-hour window.",
    "improved_answer": "Serial lactate measurement, reassessed at two hours.",
    "uncertainty": "",
}


@pytest.fixture()
def turns() -> ScriptedTurns:
    script = ScriptedTurns(
        synthesis=[SYNTHESIS], evidence=[EVIDENCE], assessment=[ASSESSMENT]
    )
    script.grading = [GRADE]
    return script


@pytest.fixture()
def provider() -> FakeProvider:
    return FakeProvider(
        articles=[
            FakeArticle(pmid="30012345", title="Lactate targets", abstract=ABSTRACT)
        ]
    )


@pytest.fixture()
def client(settings: Settings, turns: ScriptedTurns, provider: FakeProvider):
    app = create_app(
        settings,
        transport_factory=refusing_factory(),
        provider_factory=lambda: provider,
    )
    with TestClient(app, base_url=LOCAL_ORIGIN) as test_client:
        # The turn factory is the seam: a scripted script, never a real runner.
        app.state.turn_factory = turns
        app.state.build_service._turn_factory = turns
        yield test_client


def upload(client: TestClient, pile_id: str, name: str, body: bytes, confidence="mid"):
    return client.post(
        f"/api/piles/{pile_id}/sources",
        files=[("files", (name, body, "text/plain"))],
        data={"confidence": confidence},
    )


def build(client: TestClient, pile_id: str) -> dict:
    preview = client.get(f"/api/piles/{pile_id}/build/preview").json()
    assert preview["blocked_reason"] == "", preview["blocked_reason"]
    started = client.post(
        f"/api/piles/{pile_id}/build",
        json={
            "batch_id": preview["batch_id"],
            "selection_hash": preview["selection_hash"],
        },
    )
    assert started.status_code == 202, started.text
    return preview


class TestTheWholeFlow:
    def test_upload_preview_build_points(
        self, client: TestClient, turns: ScriptedTurns, provider: FakeProvider
    ) -> None:
        pile = client.post(
            "/api/piles", json={"title": "Sepsis", "tier": "mid"}
        ).json()

        # --- upload ---------------------------------------------------------
        uploaded = upload(client, pile["id"], "lecture.txt", LECTURE.encode())
        assert uploaded.status_code == 201
        body = uploaded.json()
        assert body["accepted"] == 1 and body["rejected"] == 0
        source = body["results"][0]["source"]
        assert source["status"] == "extracted"
        assert source["coverage"]["chars_covered"] == 0

        # --- preview: the disclosure names what would be sent ---------------
        preview = client.get(f"/api/piles/{pile['id']}/build/preview").json()
        assert preview["excerpt_count"] >= 1
        assert preview["excerpts"][0]["display_name"] == "lecture.txt"
        assert preview["excerpts"][0]["confidence_label"] == "Medium"
        assert QUOTE in preview["excerpts"][0]["text"]
        assert "OpenAI" in preview["disclosure"]["destination"]
        assert len(preview["selection_hash"]) == 64

        # --- build ----------------------------------------------------------
        started = client.post(
            f"/api/piles/{pile['id']}/build",
            json={
                "batch_id": preview["batch_id"],
                "selection_hash": preview["selection_hash"],
            },
        )
        assert started.status_code == 202
        status = client.get(f"/api/piles/{pile['id']}/build/status").json()
        assert status["run"]["status"] == "succeeded", status["run"]
        assert status["run"]["point_count"] == 1
        assert status["coverage"]["chars_covered"] > 0

        # Only short public topic words reached the provider.
        assert provider.queries == ['"septic shock"']
        assert LECTURE[:40] not in " ".join(provider.queries)

        # --- the point, with its provenance ---------------------------------
        points = client.get("/api/points").json()
        assert len(points) == 1
        point = points[0]
        assert point["support"] == "evidence_supported"
        assert point["support_label"] == "Evidence-supported, machine reviewed"
        assert "not clinically validated" in point["support_meaning"]
        assert point["citations"][0]["display_name"] == "lecture.txt"
        assert point["evidence"][0]["pmid"] == "30012345"
        assert point["evidence_grade"] == "abstract_only"

        # Lite keeps source-backed points for pages without building a question bank.
        assert status["run"]["question_count"] == 0
        assert turns.prompts("assessment") == []
        today = client.get("/api/today").json()
        assert "tutor" not in today and "recall" not in today
        assert today["sources"]["usable"] == 1


    def test_a_stale_preview_is_refused_with_a_reason(self, client: TestClient) -> None:
        pile = client.post("/api/piles", json={"title": "Sepsis", "tier": "mid"}).json()
        uploaded = upload(client, pile["id"], "lecture.txt", LECTURE.encode())
        source_id = uploaded.json()["results"][0]["source"]["id"]
        preview = client.get(f"/api/piles/{pile['id']}/build/preview").json()

        client.patch(f"/api/sources/{source_id}", json={"excluded": True})
        refused = client.post(
            f"/api/piles/{pile['id']}/build",
            json={
                "batch_id": preview["batch_id"],
                "selection_hash": preview["selection_hash"],
            },
        )
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "selection_changed"






class TestUploadHandling:
    def test_several_files_each_succeed_or_fail_on_their_own(
        self, client: TestClient
    ) -> None:
        pile = client.post("/api/piles", json={"title": "Mixed", "tier": "low"}).json()
        response = client.post(
            f"/api/piles/{pile['id']}/sources",
            files=[
                ("files", ("good.txt", LECTURE.encode(), "text/plain")),
                ("files", ("deck.ppt", b"old binary powerpoint", "application/mspowerpoint")),
                ("files", ("renamed.pdf", b"PK\x03\x04not really a pdf", "application/pdf")),
            ],
            data={"confidence": "low"},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["accepted"] == 1
        assert body["rejected"] == 2
        by_name = {entry["filename"]: entry for entry in body["results"]}
        assert by_name["good.txt"]["outcome"] == "stored"
        assert ".pptx" in by_name["deck.ppt"]["message"]
        assert "renamed" in by_name["renamed.pdf"]["message"].lower()

    def test_reuploading_the_same_bytes_is_a_duplicate(self, client: TestClient) -> None:
        pile = client.post("/api/piles", json={"title": "Sepsis", "tier": "mid"}).json()
        upload(client, pile["id"], "lecture.txt", LECTURE.encode())
        again = upload(client, pile["id"], "lecture.txt", LECTURE.encode())
        entry = again.json()["results"][0]
        assert entry["outcome"] == "duplicate"
        assert "nothing changed" in entry["message"].lower()

    def test_a_pile_holding_sources_refuses_to_be_deleted(
        self, client: TestClient
    ) -> None:
        pile = client.post("/api/piles", json={"title": "Sepsis", "tier": "mid"}).json()
        upload(client, pile["id"], "lecture.txt", LECTURE.encode())
        refused = client.delete(f"/api/piles/{pile['id']}")
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "pile_in_use"
        assert client.get(f"/api/piles/{pile['id']}/sources").json()

    def test_asked_to_delete_everything_a_pile_goes_with_its_material(self, client: TestClient) -> None:
        """Feedback of 11 October: a pile can always be deleted, files, points and all."""
        pile = client.post("/api/piles", json={"title": "Sepsis", "tier": "mid"}).json()
        keep = client.post("/api/piles", json={"title": "Kept", "tier": "mid"}).json()
        upload(client, pile["id"], "lecture.txt", LECTURE.encode())
        upload(client, keep["id"], "lecture.txt", LECTURE.encode())
        build(client, pile["id"])
        assert client.get("/api/points", params={"pile_id": pile["id"]}).json()
        gone = client.delete(f"/api/piles/{pile['id']}", params={"everything": "true"})
        assert gone.status_code == 204, gone.text
        assert client.get(f"/api/piles/{pile['id']}").status_code == 404
        assert all(entry["id"] != pile["id"] for entry in client.get("/api/piles").json())
        # The other pile's copy of the same file is untouched.
        assert client.get(f"/api/piles/{keep['id']}/sources").json()


class TestRecheckRecovery:
    def test_a_fully_covered_pile_can_be_reopened_over_http(
        self, client: TestClient
    ) -> None:
        pile = client.post("/api/piles", json={"title": "Sepsis", "tier": "mid"}).json()
        upload(client, pile["id"], "lecture.txt", LECTURE.encode())
        build(client, pile["id"])

        exhausted = client.get(f"/api/piles/{pile['id']}/build/preview").json()
        assert exhausted["excerpt_count"] == 0
        assert "already been through a build" in exhausted["blocked_reason"]

        reopened = client.post(f"/api/piles/{pile['id']}/recheck").json()
        assert reopened["segments_reopened"] >= 1
        assert "Nothing was released" in reopened["note"]

        fresh = client.get(f"/api/piles/{pile['id']}/build/preview").json()
        assert fresh["excerpt_count"] >= 1
        assert fresh["blocked_reason"] == ""


class TestBackupBundle:
    def test_a_backup_carries_the_database_and_the_originals(
        self, client: TestClient, data_dir: Path
    ) -> None:
        pile = client.post("/api/piles", json={"title": "Sepsis", "tier": "mid"}).json()
        upload(client, pile["id"], "lecture.txt", LECTURE.encode())

        backup = client.post("/api/backup")
        assert backup.status_code == 201
        detail = backup.json()
        assert detail["attachments_included"] == 1
        assert detail["attachments_missing"] == 0
        assert detail["restorable"] is True

        bundle = data_dir / "backups" / detail["filename"]
        with zipfile.ZipFile(bundle) as archive:
            names = archive.namelist()
        assert "vademecum.sqlite3" in names
        assert any(name.startswith("attachments/sources/") for name in names)

        verified = client.post(f"/api/backup/{detail['filename']}/verify").json()
        assert verified["ok"] is True
        assert verified["attachments_verified"] == 1
        assert verified["problems"] == []

    def test_an_export_lists_the_attachments_with_their_digests(
        self, client: TestClient
    ) -> None:
        pile = client.post("/api/piles", json={"title": "Sepsis", "tier": "mid"}).json()
        upload(client, pile["id"], "lecture.txt", LECTURE.encode())

        exported = client.post("/api/export").json()
        assert exported["attachments"] == 1
        assert exported["counts"]["sources"] == 1
        assert exported["counts"]["source_segments"] >= 1

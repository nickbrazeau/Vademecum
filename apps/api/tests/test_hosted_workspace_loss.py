"""The hosted desk must never interpret lost records as a first visit."""

import shutil
import sqlite3
from contextlib import closing

import pytest
from conftest import LOCAL_ORIGIN
from fastapi.testclient import TestClient
from hosted import auth, enroll_everyone, hosted_app, make_flag
from vademecum.config import DATABASE_FILENAME
from vademecum.db import connect
from vademecum.tenancy import ESTABLISHED


def empty_database(path):
    path.unlink()
    with closing(sqlite3.connect(path)) as db:
        db.execute("VACUUM")


@pytest.mark.parametrize("lose", [
    lambda file: file.unlink(),
    lambda file: file.write_bytes(b""),
    lambda file: shutil.rmtree(file.parent),
    empty_database,
    lambda file: file.write_bytes(b"invalid" * 200),
])
def test_no_empty_desk_before_a_backup_even_after_a_restart(tmp_path, lose, caplog):
    root = tmp_path / "hosted"
    file = root / "learners/private_learner" / DATABASE_FILENAME
    mark = root / ESTABLISHED / "private_learner"
    with TestClient(hosted_app(root), base_url=LOCAL_ORIGIN) as desk:
        enroll_everyone(desk.app)
        assert not mark.exists()
        make_flag(desk, "Which study designs use random allocation?")
        assert mark.read_bytes() == b"" and mark.stat().st_mode & 0o077 == 0
        lose(file)
        before = file.read_bytes() if file.exists() else None
        assert desk.get("/api/flags", headers=auth("learner")).status_code == 503
        assert desk.get("/api/flags", headers=auth("peer")).json() == []
    with TestClient(hosted_app(root), base_url=LOCAL_ORIGIN) as restarted:
        for path in ("/api/flags", "/api/workspace/export"):
            reply = restarted.get(path, headers=auth("learner"))
            assert reply.status_code == 503 and reply.json()["error"]["code"] == "workspace_unavailable"
            assert "private_learner" not in reply.text and str(root) not in reply.text
        assert restarted.post("/api/flags", headers=auth("learner"), json={"text": "Which test?"}).status_code == 503
        assert (file.read_bytes() if file.exists() else None) == before
        assert "private_learner" not in caplog.text and str(file) not in caplog.text
        assert restarted.get("/api/flags", headers=auth("peer")).json() == []
        assert restarted.get("/api/health").status_code == 200
        # Intentional deletion remains possible for the owner, including when the file itself cannot open.
        confirm = {"confirm": "delete everything"}
        assert restarted.request("DELETE", "/api/workspace", headers=auth("faculty"), json=confirm).status_code == 403
        assert mark.is_file()
        assert restarted.request("DELETE", "/api/workspace", headers=auth("learner"), json=confirm).status_code == 200
        assert not mark.exists() and not file.parent.exists() and (root / "deleted/private_learner").is_file()
    with TestClient(hosted_app(root), base_url=LOCAL_ORIGIN) as fresh:
        assert fresh.get("/api/flags", headers=auth("learner")).json() == []
        assert mark.exists() and (root / "deleted/private_learner").is_file()


def test_upgrade_counts_files_without_opening_workspaces(tmp_path):
    root = tmp_path / "hosted"
    with TestClient(hosted_app(root), base_url=LOCAL_ORIGIN) as desk:
        enroll_everyone(desk.app)
        make_flag(desk, "Which design measures prevalence?")
    shutil.rmtree(root / ESTABLISHED)  # As on an earlier release.
    with TestClient(hosted_app(root), base_url=LOCAL_ORIGIN) as desk:
        assert not desk.app.state.workspaces.known()
        assert [mark.name for mark in (root / ESTABLISHED).iterdir()] == ["private_learner"]
        shutil.rmtree(root / "learners")
        assert desk.get("/api/flags", headers=auth("learner")).status_code == 503
        assert not (root / "learners/private_learner").exists()


def test_sqlite_cannot_recreate_a_file_lost_between_the_check_and_open(tmp_path):
    file = tmp_path / "directory #1?%" / DATABASE_FILENAME
    file.parent.mkdir()
    with closing(connect(file)) as db:
        db.execute("CREATE TABLE test (n INTEGER)")
    with closing(connect(file, existing=True)) as db:
        db.execute("INSERT INTO test VALUES (1)")
    file.unlink()
    with pytest.raises(sqlite3.DatabaseError):
        connect(file, existing=True)
    assert not file.exists()

"""Flashcards and preferences (ADR 0024): cards written from a page and cited,
drawn with the Improvement Map's weight behind them, reviewed locally; and the
tabs the owner chooses to see, with Today and Settings always there."""

from __future__ import annotations

import random
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import LOCAL_ORIGIN, refusing_factory
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.model.encyclopedia import check_cards
from vademecum.storage import encyclopedia as pages
from vademecum.storage import flashcards as store
from vademecum.storage import preferences
from vademecum.storage.maintenance import EXPORTED_TABLES
from vademecum.storage.sync import DOMI_OWNED, SYNCED_TABLES

HANDLES = {"p1": "lp_one"}


def test_cards_are_checked_for_a_front_a_back_and_a_citation() -> None:
    drafts = check_cards(
        {
            "cards": [
                {"front": "Lactate above ___ mmol/L marks hypoperfusion in sepsis.", "back": "2 mmol/L.", "points": ["p1"]},
                {"front": "According to the text, what is the threshold?", "back": "2.", "points": ["p1"]},
                {"front": "What is the threshold?", "back": "2.", "points": ["p9"]},
                {"front": "", "back": "2.", "points": ["p1"]},
            ]
        },
        handles=HANDLES,
    )
    assert [d["hold_reason"] for d in drafts] == [
        "",
        "The front leans on 'the text' instead of standing on its own.",
        "The card cites none of the page's points, so its answer cannot be traced to a source.",
    ]


def _page(connection, topic: str, point_ids: list[str]):
    return pages.upsert_entry(
        connection, topic=topic, title=topic.title(), specialty_id=None, summary="", sections=[], point_ids=point_ids, points_hash_value=topic
    )


def _real_point(client: TestClient) -> str:
    """A learning point the gates accept: unheld, machine reviewed. Made the honest way, through a pile."""
    from test_end_to_end import LECTURE, upload

    pile = client.post("/api/piles", json={"title": "Sepsis", "tier": "mid"}).json()
    assert upload(client, pile["id"], "lecture.txt", LECTURE.encode()).status_code == 201
    return pile["id"]




def test_a_rewritten_page_holds_cards_whose_points_left(connection) -> None:
    entry = _page(connection, "t", ["lp_a", "lp_b"])
    store.insert_cards(connection, entry_id=entry.id, topic="t", entry_version=1, drafts=[
        {"front": "One?", "back": "a", "point_ids": ["lp_a"]},
        {"front": "Two?", "back": "b", "point_ids": ["lp_b"]},
        {"front": "Two?", "back": "b", "point_ids": ["lp_b"]},
    ])
    assert len(store.cards_for_entry(connection, entry.id)) == 2
    _page(connection, "t", ["lp_a"])
    assert {card.front: card.status for card in store.cards_for_entry(connection, entry.id)} == {"One?": "eligible", "Two?": "held"}


def test_preferences_keep_today_and_settings_and_follow_the_catalogue(connection) -> None:
    default = preferences.get_preferences(connection)
    assert default["visible_tabs"][0] == "today" and default["visible_tabs"][-1] == "settings"
    chosen = preferences.set_visible_tabs(connection, ["tutor", "bogus", "podcasts"])
    assert chosen["visible_tabs"] == ["today", "podcasts", "settings"]
    assert preferences.set_visible_tabs(connection, [])["visible_tabs"] == ["today", "settings"]


def test_a_tab_added_after_the_owner_chose_is_shown(connection) -> None:
    import json

    connection.execute(
        "INSERT INTO app_state (key, value, updated_at) VALUES ('preferences', ?, '2026-10-01T00:00:00Z')",
        (json.dumps({"visible_tabs": ["today", "tutor", "settings"], "known_tabs": ["today", "tutor", "flashcards", "encyclopedia", "map", "podcasts", "settings"]}),),
    )
    connection.commit()
    assert preferences.get_preferences(connection)["visible_tabs"] == ["today", "notes", "foundation", "settings"]


def test_a_saved_choice_of_sources_or_construction_means_foundation(connection) -> None:
    """Feedback of 10 October: the two pages became one."""
    import json

    connection.execute(
        "INSERT INTO app_state (key, value, updated_at) VALUES ('preferences', ?, '2026-10-01T00:00:00Z')",
        (json.dumps({"visible_tabs": ["today", "sources", "settings"], "order": ["today", "construction", "tutor", "sources"], "known_tabs": ["sources", "construction"]}),),
    )
    connection.commit()
    found = preferences.get_preferences(connection)
    assert "foundation" in found["visible_tabs"] and "sources" not in found["order"] and "construction" not in found["order"]
    assert found["order"][1] == "foundation"


def test_preferences_over_the_api(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data", host="127.0.0.1", port=8765, sources_folder_enabled=False)
    app = create_app(settings, transport_factory=refusing_factory())
    with TestClient(app, base_url=LOCAL_ORIGIN) as c:
        before = c.get("/api/preferences").json()
        assert "experimental" not in before["visible_tabs"] and any(tab["name"] == "settings" and tab["fixed"] for tab in before["tabs"])
        # Flashcards are inside the Tutor now (feedback of 16 October): a choice naming them means the Tutor.
        after = c.put("/api/preferences", json={"visible_tabs": ["encyclopedia", "flashcards"]}).json()
        assert after["visible_tabs"] == ["today", "encyclopedia", "settings"]
        assert c.get("/api/preferences").json()["visible_tabs"] == after["visible_tabs"]


def test_the_new_tables_sync_and_export() -> None:
    assert "flashcards" in SYNCED_TABLES and "flashcards" in DOMI_OWNED and "flashcards" in EXPORTED_TABLES
    assert "flashcard_reviews" in SYNCED_TABLES and "flashcard_reviews" not in DOMI_OWNED and "flashcard_reviews" in EXPORTED_TABLES


def test_the_owner_orders_the_tabs_between_today_and_settings(connection) -> None:
    moved = preferences.set_visible_tabs(connection, ["encyclopedia", "podcasts", "foundation"], ["settings", "podcasts", "today", "encyclopedia", "bogus"])
    assert moved["order"][0] == "today" and moved["order"][-1] == "settings"
    assert moved["order"][1:3] == ["podcasts", "encyclopedia"], "the owner's order first, then the rest in catalogue order"
    assert moved["visible_tabs"] == ["today", "podcasts", "encyclopedia", "foundation", "settings"]
    assert [tab["name"] for tab in moved["tabs"]] == moved["order"]
    again = preferences.set_visible_tabs(connection, ["tutor"])
    assert again["order"] == moved["order"], "choosing tabs again keeps the order"


def test_the_listening_speed_is_a_shared_preference(tmp_path: Path) -> None:
    """ADR 0027: chosen once, on any device, and kept with the other preferences (which sync)."""
    settings = Settings(data_dir=tmp_path / "data", host="127.0.0.1", port=8765, sources_folder_enabled=False)
    app = create_app(settings, transport_factory=refusing_factory())
    with TestClient(app, base_url=LOCAL_ORIGIN) as c:
        assert c.get("/api/preferences").json()["podcast_speed"] == 1.0
        assert c.put("/api/preferences", json={"podcast_speed": 2}).json()["podcast_speed"] == 2.0
        assert c.put("/api/preferences", json={"podcast_speed": 3}).status_code == 409
        kept = c.get("/api/preferences").json()
        assert kept["podcast_speed"] == 2.0 and "daily_goal" not in kept, "lite has no review goal"

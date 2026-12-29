"""Every address the hosted server answers at, and who may use it."""

import re

import pytest
from hosted import asking, auth  # noqa: F401 - registers the shared fixtures
from hosted import (
    pilot as pilot_fixture,  # noqa: F401
)

# Whoever adds a route names it here, in the group of those who may use it. "Browser" keeps assistants out.
HOSTED = {
    "anyone": "GET /health",
    "member": "GET /pilot/access",
    "resident": """
        GET /flags, POST /flags, GET /flags/{flag_id}, PATCH /flags/{flag_id}, DELETE /flags/{flag_id}, POST /flags/{flag_id}/clear,
        GET /flags/{flag_id}/bundle, POST /flags/{flag_id}/bundle, POST /flags/{flag_id}/bundle/start,
        POST /flags/{flag_id}/bundle/check, POST /flags/{flag_id}/bundle/check/start, GET /pilot/gaps,
        GET /learner-profile, PUT /learner-profile, GET /learning-plan, POST /learning-plan/items, PATCH /learning-plan/items/{item_id},
        GET /learning-events, GET /board-scores, POST /board-scores, GET /arxive, GET /improvement-map, GET /improvement-map/strengths,
        GET /cases/settings, PUT /cases/settings, GET /literature/topics, POST /literature/topics, PATCH /literature/topics/{topic_id},
        DELETE /literature/topics/{topic_id}, GET /literature/settings, PUT /literature/settings, GET /literature/updates,
        PATCH /literature/updates/{update_id}, POST /literature/check""",
    "resident's assistant": "POST /pilot/bundle-requests/offer, POST /pilot/bundle-requests/resume",
    "resident's browser": """
        GET /flags/{flag_id}/bundle/podcast, POST /pilot/report-areas, DELETE /pilot/report-areas/{report_id},
        GET /pilot/review-topics, POST /pilot/review-topics, GET /workspace, GET /workspace/export, DELETE /workspace,
        DELETE /learning-plan/items/{item_id}, DELETE /board-scores/{score_id}""",
    "director": "POST /director/proposals/review/start, POST /director/proposals/review",
    "director's browser": """
        GET /director/sources, POST /director/sources, GET /director/sources/{document_id}, PATCH /director/sources/{document_id},
        DELETE /director/sources/{document_id},
        POST /director/extract, POST /director/held-search, POST /director/study-context, GET /director/objectives,
        POST /director/objectives, DELETE /director/objectives/{objective_id}, POST /director/coverage,
        POST /director/reference-check, GET /director/proposals, POST /director/proposals/{proposal_id},
        POST /director/sources/batch, POST /director/sources/hold, POST /director/objectives/batch, GET /director/readings,
        POST /director/readings/draw, POST /director/sources/{document_id}/readings, GET /director/readers, DELETE /director/readers""",
}
# These join them only where the program has turned on practice questions (ADR 0052).
WITH_QUESTIONS = {
    "resident": """
        POST /flags/{flag_id}/bundle/questions/start, POST /flags/{flag_id}/bundle/questions,
        POST /flags/{flag_id}/bundle/questions/check""",
    "resident's browser": "GET /flags/{flag_id}/bundle/questions, POST /flags/{flag_id}/bundle/questions/{question_id}",
}


@pytest.mark.parametrize(("profile", "more"), [("pilot", {}), ("asking", WITH_QUESTIONS)])
def test_the_hosted_server_answers_at_these_addresses_and_each_admits_only_those_it_is_for(request, profile, more, monkeypatch):
    pilot = request.getfixturevalue(profile)
    listed = {who: routes.split(",") + (more[who].split(",") if who in more else []) for who, routes in HOSTED.items()}
    groups = {who: {" ".join(route.split()) for route in routes} for who, routes in listed.items()}
    live = {f"{method.upper()} {path.removeprefix('/api')}" for path, methods in pilot.app.openapi()["paths"].items() for method in methods}
    assert live == set().union(*groups.values()) and sum(map(len, groups.values())) == len(live)

    def refused(route, name=None):
        """Whether it turns this person away before it looks at what they sent, which is nothing."""
        method, path = route.split()
        reply = pilot.request(method, "/api" + re.sub(r"\{\w+\}", "x", path), headers=auth(name) if name else {})
        return reply.status_code in (401, 403)

    people = {"resident": "learner", "director": "faculty"}
    for who, routes in groups.items():
        role = who.partition("'")[0]
        for route in sorted(routes):
            assert refused(route) == (who != "anyone"), route
            assert refused(route, "unassigned") == (who != "anyone"), route
            for other, name in people.items():
                assert refused(route, name) == (who == "resident's assistant" or role in people and role != other), (route, name)
    monkeypatch.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)  # Now an assistant asks for them.
    for who, routes in groups.items():
        for route in sorted(routes):
            assert refused(route, "learner") == (who not in ("anyone", "member", "resident", "resident's assistant")), route
            assert refused(route, "faculty") == (who not in ("anyone", "director")), route

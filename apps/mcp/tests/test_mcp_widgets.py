"""The lite dashboard is the only registered inline app; retired cards stay absent."""

from __future__ import annotations

import re

import pytest
from mcp import Client
from tests.mcp_support import call

from vademecum_mcp.widgets import APP_URI, MIME_TYPE

pytestmark = pytest.mark.anyio


async def test_the_dashboard_is_the_only_resource_with_the_apps_mime_type(mcp_client: Client) -> None:
    by_uri = {str(resource.uri): resource for resource in (await mcp_client.list_resources()).resources}
    assert set(by_uri) == {APP_URI, "ui://vademecum/app.html"}
    assert re.fullmatch(r"ui://vademecum/app-[0-9a-f]{10}\.html", APP_URI)
    for uri, resource in by_uri.items():
        assert resource.mime_type == MIME_TYPE, uri
        meta = resource.meta or {}
        assert meta["ui"]["prefersBorder"] is True
        assert meta["ui"]["csp"] == {"connectDomains": [], "resourceDomains": [], "frameDomains": []}
        assert meta["openai/widgetDescription"]
        assert "domain" not in meta["ui"]


async def test_the_dashboard_tools_point_at_the_app(mcp_client: Client) -> None:
    tools = {tool.name: tool for tool in (await mcp_client.list_tools()).tools}
    for name in ("get_today", "open_vademecum"):
        assert tools[name].meta["ui"]["resourceUri"] == APP_URI
        assert tools[name].meta["openai/outputTemplate"] == APP_URI
    assert tools["app_request"].meta["ui"]["visibility"] == ["app"]
    for name, tool in tools.items():
        if name not in {"get_today", "open_vademecum", "app_request"}:
            assert not (tool.meta or {}).get("ui"), name


async def test_the_domain_is_declared_when_the_public_url_is_known(api) -> None:
    from vademecum_mcp.server import create_server

    async with Client(create_server(api, public_url="https://vademecum.example")) as client:
        for resource in (await client.list_resources()).resources:
            assert resource.meta["ui"]["domain"] == "https://vademecum.example"
            assert resource.meta["openai/widgetDomain"] == "https://vademecum.example"


async def test_the_cover_sheet_has_generation_content_without_study_metrics(mcp_client: Client) -> None:
    today = await call(mcp_client, "get_today", {})
    for key in ("encyclopedia", "held", "literature", "recent_flags", "open_flag_count", "sources"):
        assert key in today
    assert not {"recall", "tutor", "dashboard"}.intersection(today)


async def test_an_earlier_build_address_draws_the_current_dashboard(mcp_client: Client) -> None:
    current = await mcp_client.read_resource(APP_URI)
    older = await mcp_client.read_resource("ui://vademecum/app-0123456789.html")
    fixed = await mcp_client.read_resource("ui://vademecum/app.html")
    assert current.contents[0].text == older.contents[0].text == fixed.contents[0].text
    assert len(current.contents[0].text) > 1000

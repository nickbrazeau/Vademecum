"""The Vademecum lite dashboard as a self-contained MCP App.

The app loads its encyclopedia, podcasts and source library only through the
app_request allowlist; its sandbox makes no network requests of its own.
"""

from __future__ import annotations

from importlib import resources
from typing import Any

from mcp.server import MCPServer

MIME_TYPE = "text/html;profile=mcp-app"


def _version(name: str) -> str:
    """A short fingerprint of a card's contents. ChatGPT keeps a card by its address,
    so each build gets its own address and a refreshed connector draws the current one
    (feedback of 7 October); older addresses still answer, with the current card."""
    import hashlib

    try:
        data = resources.files(__package__).joinpath(name).read_bytes()
    except (FileNotFoundError, OSError):
        return "0"
    return hashlib.sha256(data).hexdigest()[:10]


# The whole web app, built into one document (ADR 0014; apps/web `build:app`).
APP_URI = f"ui://vademecum/app-{_version('app.html')}.html"
# Addresses a host may still hold from before: the fixed names, and any earlier build.
LEGACY_APP_URI = "ui://vademecum/app.html"

APP_DESCRIPTION = (
    "Vademecum lite: encyclopedia pages, podcast episodes, notes and sources. "
    "Reads and writes through the app_request tool only."
)


def _read(name: str) -> str:
    return resources.files(__package__).joinpath(name).read_text(encoding="utf-8")


def _resource_meta(domain: str | None, description: str) -> dict[str, Any]:
    ui: dict[str, Any] = {
        "prefersBorder": True,
        # No fetch, no asset, no frame: the card is complete as served.
        "csp": {"connectDomains": [], "resourceDomains": [], "frameDomains": []},
    }
    if domain:
        ui["domain"] = domain
    return {
        "ui": ui,
        "openai/widgetDescription": description,
        "openai/widgetPrefersBorder": True,
        "openai/widgetCSP": {"connect_domains": [], "resource_domains": []},
        **({"openai/widgetDomain": domain} if domain else {}),
    }


def tool_meta(uri: str, *, invoking: str, invoked: str, callable_from_card: bool = False) -> dict[str, Any]:
    """What a tool declares to be drawn by a card (both spellings the host reads)."""
    meta: dict[str, Any] = {
        "ui": {"resourceUri": uri},
        "openai/outputTemplate": uri,
        "openai/toolInvocation/invoking": invoking[:64],
        "openai/toolInvocation/invoked": invoked[:64],
    }
    if callable_from_card:
        meta["ui"]["visibility"] = ["model", "app"]
        meta["openai/widgetAccessible"] = True
    return meta


def register(mcp: MCPServer, *, domain: str | None = None) -> None:
    @mcp.resource(
        APP_URI,
        name="Vademecum dashboard",
        description=APP_DESCRIPTION,
        mime_type=MIME_TYPE,
        meta=_resource_meta(domain, APP_DESCRIPTION),
    )
    def app_document() -> str:
        return _read("app.html")

    # A host holding an older address (a connector not refreshed since) still gets
    # the current card rather than nothing.
    @mcp.resource(LEGACY_APP_URI, name="Vademecum dashboard (earlier address)", description=APP_DESCRIPTION, mime_type=MIME_TYPE,
                  meta=_resource_meta(domain, APP_DESCRIPTION))
    def app_document_legacy() -> str:
        return _read("app.html")

    @mcp.resource("ui://vademecum/app-{version}.html", name="Vademecum dashboard (any build)", description=APP_DESCRIPTION,
                  mime_type=MIME_TYPE, meta=_resource_meta(domain, APP_DESCRIPTION))
    def app_document_any(version: str) -> str:
        return _read("app.html")

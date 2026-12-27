"""docs/technical-overview.md is what an IT or privacy reviewer reads. Here it is held against the code: a setting, a
lifetime or a tool that changes in one place and not in the other fails."""

import asyncio
import re

import pytest
from vademecum.config import Settings
from vademecum.storage import bundles
from vademecum_mcp.api_client import ApiClient
from vademecum_mcp.auth import passphrase, store
from vademecum_mcp.config import McpSettings
from vademecum_mcp.server import create_server

from deploy.vm import backup
from scripts import host

TEXT = (host.ROOT / "docs/technical-overview.md").read_text()
IN_ONE_LINE = " ".join(TEXT.split())


def table(title: str) -> list[list[str]]:
    """The rows of the tables below one heading, without their first two lines."""
    chapter = re.search(rf"^## [\d. ]*{re.escape(title)}\n(.*?)(?=^## |\Z)", TEXT, re.MULTILINE | re.DOTALL)[1]
    return [line.strip("| ").split(" | ") for line in re.findall(r"(?<!\n\n)^\|(?! ---).*", chapter, re.MULTILINE)]


def kit(name: str) -> str:
    return (host.KIT / name).read_text()


# --- the settings -----------------------------------------------------------------------------

SETTINGS = {name.strip("`"): rest for name, *rest in table("Settings of the hosted service")}

# The personal product's. A new setting fails below until someone has put it here or in the table.
PERSONAL = {f"VADEMECUM_{name}" for name in """
    WEB_PORT CODEX_PATH CLAUDE_PATH APPSERVER_REQUEST_TIMEOUT APPSERVER_STARTUP_TIMEOUT APPSERVER_TURN_TIMEOUT SOURCES_DIR
    SOURCES_SCAN_INTERVAL PARENT_PID SYNC_ROLE SYNC_PEER_URL SYNC_TOKEN SYNC_ACCEPT_TOKEN SYNC_INTERVAL SYNC_SCOPE SITE_ID
    SITE_NAME HOST_TURN_TTL LITERATURE_REQUEST_TIMEOUT LITERATURE_INTERVAL_HOURS LITERATURE_MAX_RESULTS LITERATURE_CONTACT_EMAIL
    LITERATURE_NCBI_KEY CASES_INTERVAL_HOURS CASES_MAX_RESULTS MCP_PASSPHRASE""".split()}


def written(default: object) -> str:
    """A default the way the table writes it."""
    if default in (None, ""):
        return "not set" if default is None else "empty"
    if isinstance(default, bool):
        return f"`{str(default).lower()}`"
    return f"`{default:g}`" if isinstance(default, float) else f"`{default}`"


def defaults() -> dict[str, set[str]]:
    """Every setting that the two services and the backup read, with its default in each."""
    found: dict[str, set[str]] = {}
    for service in (Settings, McpSettings):
        for name, field in service.model_fields.items():
            found.setdefault(f"VADEMECUM_{name.upper()}", set()).add(written(field.default))
    for name, default in re.findall(r'environ\.get\("(VADEMECUM_\w+)", "([^"]+)"\)', kit("backup.py")):
        found.setdefault(name, {written(default)})
    return found


def test_every_setting_is_in_the_table_with_its_default_or_belongs_to_the_personal_product():
    known = defaults()
    assert known.keys() - SETTINGS.keys() == PERSONAL and not PERSONAL & SETTINGS.keys()
    assert SETTINGS.keys() <= known.keys()
    for name in SETTINGS:
        assert known[name] == {SETTINGS[name][0]}, name


def test_the_table_says_what_the_settings_file_of_the_machine_sets():
    there = dict(line.split("=", 1) for line in kit("vademecum.env").splitlines() if line and not line.startswith("#"))
    for name, (_, machine, meaning) in SETTINGS.items():
        assert machine == (f"`{there[name]}`" if name in there else "default") and meaning, name
    assert all(f"`{name}`" in TEXT for name in there)


# --- lifetimes and other numbers --------------------------------------------------------------


def lasts(seconds: int) -> str:
    size, unit = next((size, unit) for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")) if seconds % size == 0)
    return f"{seconds // size} {unit}" + "s" * (seconds != size)


@pytest.mark.parametrize(("what", "seconds"), [
    ("Access token of an assistant", McpSettings.model_fields["mcp_access_token_ttl"].default),
    ("Refresh token of an assistant", McpSettings.model_fields["mcp_refresh_token_ttl"].default),
    ("Session in a browser", McpSettings.model_fields["mcp_desk_session_ttl"].default),
    ("Invitation code", store.INVITE_TTL_SECONDS),
    ("Lock after wrong tries", store.LOCKOUT_WINDOW_SECONDS),
])
def test_a_sign_in_lasts_as_long_as_the_overview_says(what, seconds):
    told = next(row[1] for row in table("Assistants") if row[0].startswith(what))
    assert re.match(rf"{lasts(seconds)}\b", told), told


def test_the_numbers_in_the_text_are_those_in_the_code():
    space, days = re.search(r"SystemMaxUse=(\d+)M\\nMaxRetentionSec=(\d+)day\\n", kit("provision.sh")).groups()
    looks = int(re.search(r'"StartInterval": (\d+)', (host.ROOT / "scripts/host.py").read_text())[1])
    for told in (
        f"At most {days} days and {space} MB",
        f"the log of the machine names the handle for up to {days} days",
        f"The handle of someone who was removed is gone from it after {days} days",
        f"The operator's command, or the watch every {lasts(looks)}, checks whether the address answers",
        f"{backup.KEEP_DAYS} days, and always the newest {backup.KEEP_AT_LEAST}",
        f"At least {host.KEEP_DAYS} days, and until {host.KEEP_AT_LEAST} newer ones exist",
        f"With one sealed copy a week they are gone after {7 * host.KEEP_AT_LEAST + 1} days",
        f"stay in the machine for another {backup.KEEP_DAYS} days",
        f"a passphrase of at least {passphrase.MIN_LENGTH} characters",
        f"scrypt (N {passphrase.N}, r {passphrase.R}, p {passphrase.P})",
        f"After {store.LOCKOUT_ATTEMPTS} wrong tries a handle is locked",
        f"After {store.HANDLE_ATTEMPTS} on one handle",
        f"After {store.ADDRESS_ATTEMPTS} from one network",
        f"Only tries of the last {lasts(store.LOCKOUT_WINDOW_SECONDS)} count",
        f"the newest {store.MAX_UNUSED_CLIENTS} that nobody approved",
    ):
        assert told in IN_ONE_LINE, told


def test_the_mark_of_a_line_from_the_assistant_is_quoted_as_it_is_shown():
    short, _ = bundles.OWN.split(". ")
    assert f'>{short}</span>' in (host.ROOT / "apps/web/src/pilot/Tutor.tsx").read_text()
    assert f'On the desk each of those is marked "{short}".' in IN_ONE_LINE and f'the mark is longer: "{bundles.OWN}"' in IN_ONE_LINE


# --- who can do what --------------------------------------------------------------------------


def tools(folder, **more) -> list[str]:
    settings = McpSettings(tenancy="multi", pilot_enabled=True, data_dir=folder, mcp_public_url=host.LOCAL, **more)
    server = create_server(ApiClient("http://127.0.0.1:1", timeout=1), settings=settings, public_url=host.LOCAL)
    return sorted(tool.name for tool in asyncio.run(server.list_tools()))


def test_the_tools_in_the_table_are_all_the_tools_an_assistant_gets(tmp_path):
    named = [tool for row in table("Assistants") for tool in re.findall(r"`(\w+)`", row[1])]
    assert sorted(named) == tools(tmp_path)
    # Those of the practice questions are named apart, because they are there only while the questions are on.
    more = re.search(r"an assistant has three more tools: ([^.]+)\.", IN_ONE_LINE)[1]
    assert sorted(named + re.findall(r"`(\w+)`", more)) == tools(tmp_path, questions_enabled=True)


# --- the other documents ----------------------------------------------------------------------


def test_no_document_calls_the_version_it_describes_a_branch():
    """Once merged, they describe what is installed."""
    pages = (host.ROOT / "docs").rglob("*.md")
    assert not [page.name for page in pages if re.search(r"\b(this|its own) branch\b", page.read_text())]

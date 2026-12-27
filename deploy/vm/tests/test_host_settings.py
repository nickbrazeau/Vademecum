"""The few settings that can be changed without an editor. Nothing else in the file is touched or shown."""

import itertools
import os
import re

import pytest
from vademecum.config import Settings
from vademecum_mcp.config import McpSettings

from deploy.vm.tests.stand_in import founded, kit, nothing_real, vm  # noqa: F401
from scripts import host

SERVING = {"vademecum-api", "vademecum-gateway"}
QUESTIONS = "# Once practice questions have passed their trial, add VADEMECUM_QUESTIONS_ENABLED=true to offer them.\n"


def read(vm, monkeypatch):
    """What both services make of the file when they start."""
    with monkeypatch.context() as patch:
        for line in vm.settings.read_text().splitlines():
            if line and not line.startswith("#"):
                patch.setenv(*line.split("=", 1))
        return Settings(), McpSettings()


def without_questions() -> str:
    """The settings file of a release that has no practice questions."""
    return "".join(line for line in kit("vademecum.env").splitlines(keepends=True) if "VADEMECUM_QUESTIONS_ENABLED" not in line)


def restarts(vm) -> int:
    return sum("systemctl restart vademecum-api vademecum-gateway" in line for line in vm.ran)


def test_the_list_shows_what_can_be_changed_and_nothing_else_of_the_file(vm, capsys):
    before = vm.settings.read_text()
    assert host.main(["setting"]) == 0 and host.main(["setting", "contact"]) == 0
    said = capsys.readouterr().out
    present = [("contact", "not set"), ("terms", "not set"), ("topics", "off")]
    assert re.findall(r"^(contact|terms|topics) +(.*)$", said, re.MULTILINE) == 2 * present
    assert all(choice.about in said for choice in host.choices().values()) and 'setting contact "name@example.org"' in said
    assert "VADEMECUM" not in said and str(vm.data) not in said and host.DATA not in said
    assert vm.settings.read_text() == before and not restarts(vm)


@pytest.mark.parametrize(("name", "value", "field"), [
    ("contact", "name@example.org", "support_contact"), ("contact", "+1 (919) 555-0100", "support_contact"),
    ("contact", "https://example.org/help?to=desk&from=vademecum#top", "support_contact"),
    ("contact", "José Müller, chief residents, room 4", "support_contact"),
    ("terms", "https://example.org/terms%20of%20use?a=1&b=2|c", "terms_url"), ("terms", " https://example.org/terms ", "terms_url"),
])
def test_a_value_arrives_whole_in_both_services_and_can_be_changed_and_taken_away(vm, monkeypatch, capsys, name, value, field):
    before = vm.settings.read_text()
    assert host.main(["setting", name, "https://example.org/first"]) == 0
    assert host.main(["setting", name, value]) == 0 and restarts(vm) == 2 and vm.active == SERVING
    assert [getattr(service, field) for service in read(vm, monkeypatch)] == [value.strip()] * 2
    assert vm.settings.read_text() == f"{before}{host.CHOICES[name].variable}={value.strip()}\n"         # The only line that is new.
    capsys.readouterr()
    assert host.main(["setting"]) == 0 and re.search(rf"^{name} +{re.escape(value.strip())}$", capsys.readouterr().out, re.MULTILINE)
    assert host.main(["setting", name, value]) == 0 and restarts(vm) == 3 and f"Done. {name}: {value.strip()}" in capsys.readouterr().out
    assert host.main(["setting", name, ""]) == 0 and vm.settings.read_text() == before and restarts(vm) == 4


def test_a_contact_that_is_no_link_is_told(vm, capsys):
    for value, plain in (("name@example.org", False), ("(919) 555-0100", False), ("https://example.org/help", False),
                         ("The chief residents, room 4", True), ("name@example", True)):
        assert host.main(["setting", "contact", value]) == 0
        assert ("as plain words and not as a link" in capsys.readouterr().out) is plain, value


def test_a_switch_says_what_comes_first_only_when_it_is_turned_on(vm, monkeypatch, capsys):
    before = vm.settings.read_text()
    assert host.main(["setting", "topics", "on"]) == 0
    said = capsys.readouterr().out
    assert "The director has to approve the list of topics before residents see it." in said and "Done. topics: on" in said
    assert read(vm, monkeypatch)[0].review_topics_enabled is True
    for word in ("off", ""):
        assert host.main(["setting", "topics", word]) == 0
    said = capsys.readouterr().out
    assert "approve" not in said and said.count("Done. topics: off") == 2
    assert vm.settings.read_text() == before and read(vm, monkeypatch)[0].review_topics_enabled is False


def test_every_switch_that_the_settings_file_mentions_can_be_turned_on(monkeypatch, tmp_path):
    def mentioned() -> list[str]:
        return re.findall(r"^#.*?(VADEMECUM_\w+)=", (host.KIT / "vademecum.env").read_text(), re.MULTILINE)

    assert sorted(mentioned()) == sorted(choice.variable for choice in host.choices().values())
    (tmp_path / "vademecum.env").write_text(without_questions() + QUESTIONS)
    monkeypatch.setattr(host, "KIT", tmp_path)
    assert "questions" in host.choices() and sorted(mentioned()) == sorted(choice.variable for choice in host.choices().values())


def test_practice_questions_ask_for_their_trial(vm, monkeypatch, tmp_path, capsys):
    (tmp_path / "kit").mkdir()
    monkeypatch.setattr(host, "KIT", tmp_path / "kit")
    for text, offered in ((without_questions(), False), (QUESTIONS, True)):
        (tmp_path / "kit/vademecum.env").write_text(text)
        if offered:
            assert host.main(["setting", "questions", "on"]) == 0
        else:                                                 # A release that does not have them offers no switch.
            with pytest.raises(SystemExit):
                host.main(["setting", "questions", "on"])
        assert ("\nVADEMECUM_QUESTIONS_ENABLED=true\n" in vm.settings.read_text()) is offered
    assert "They need a trial with real assistants before residents get them. See docs/hosted-pilot.md." in capsys.readouterr().out


@pytest.mark.parametrize(("name", "value"), [
    ("contact", "one@example.org\nVADEMECUM_MCP_PUBLIC_URL=https://example.org"), ("contact", "one\rtwo"), ("contact", "a\u2028b"),
    ("contact", '"name@example.org'), ("contact", "it's me"), ("contact", "room 4\\"), ("contact", "<b>me</b>"),
    ("contact", "x" * 301), ("contact", "http://example.org/help"), ("contact", "ask https://example.org"),
    ("contact", "\x1b[31mred"), ("contact", "\u202egro.elpmaxe"), ("terms", "http://example.org/terms"), ("terms", "example.org/terms"),
    ("terms", "javascript:alert(1)"), ("terms", "https://example.org/a b"), ("terms", 'https://example.org/"onclick'),
    ("topics", "true"), ("topics", "yes"), ("topics", "on\nVADEMECUM_CASES_ENABLED=true"),
])
def test_a_value_that_does_not_fit_changes_nothing(vm, name, value):
    before = vm.settings.read_text()
    with pytest.raises(host.Stop, match=r"Nothing changed\.$") as reason:
        host.main(["setting", name, value])
    assert vm.settings.read_text() == before and not restarts(vm) and "VADEMECUM" not in str(reason.value)


def test_the_old_value_comes_back_when_the_desk_does_not_start_with_the_new_one(vm, monkeypatch):
    assert host.main(["setting", "contact", "first@example.org"]) == 0
    before = vm.settings.read_text()
    monkeypatch.setattr(vm, "may_start", lambda: "second@example.org" not in vm.settings.read_text())
    with pytest.raises(host.Stop, match=r"so the old value is back\.$"):
        host.main(["setting", "contact", "second@example.org"])
    assert vm.settings.read_text() == before and vm.active == SERVING
    monkeypatch.setattr(vm, "may_start", lambda: False)       # Something else is wrong, and that is told as well.
    with pytest.raises(host.Stop, match=r"is back\. It does not start with that one either\. Run \./scripts/host\.sh status$"):
        host.main(["setting", "contact", ""])
    assert vm.settings.read_text() == before


@pytest.mark.parametrize("cut", ["Ctrl-C", "no connection"])
def test_a_change_that_was_cut_off_anywhere_is_completed_by_the_same_command(vm, monkeypatch, cut):
    whole, before, change = vm.inside, vm.settings.read_text(), ["setting", "contact", "name@example.org"]
    for point in itertools.count(1):
        vm.settings.write_text(before)
        left, said = point, ""

        def inside(words, sent):
            nonlocal left
            left -= 1
            if left == 0 and "restart" in words:
                vm.active.clear()                             # They were stopped, and nobody saw them start again.
            if left == 0 and cut == "Ctrl-C":
                raise KeyboardInterrupt
            return whole(words, sent) if left > 0 else (255, "", "the connection was lost")

        with monkeypatch.context() as patch:
            patch.setattr(vm, "inside", inside)
            try:
                host.main(change)
            except (KeyboardInterrupt, host.Stop) as reason:
                said = str(reason)
        if left > 0:
            break
        untouched = vm.settings.read_text() == before and vm.active == SERVING
        assert untouched or said.endswith("The desk may be off. Run the same command again."), point
        assert host.main(change) == 0 and vm.active == SERVING and "=name@example.org\n" in vm.settings.read_text(), point
    assert point > 7 and "Done." not in said


def test_the_same_value_again_is_no_success_while_the_desk_does_not_start(vm, monkeypatch):
    assert host.main(["setting", "contact", "name@example.org"]) == 0
    monkeypatch.setattr(vm, "may_start", lambda: "name@example.org" not in vm.settings.read_text())
    with pytest.raises(host.Stop, match=r"^It was set like that before, and the desk does not start with it\. Set another value"):
        host.main(["setting", "contact", "name@example.org"])
    assert host.main(["setting", "contact", ""]) == 0 and vm.active == SERVING               # Which helps.


def test_a_desk_that_starts_and_does_not_answer_counts_as_one_that_did_not_start(vm):
    before = vm.settings.read_text()
    vm.fails.add("curl -fsS")
    with pytest.raises(host.Stop, match="so the old value is back"):
        host.main(["setting", "topics", "on"])
    assert vm.settings.read_text() == before


def test_the_file_keeps_the_mode_it_was_installed_with(vm):
    usual = os.umask(0o077)
    try:
        assert host.main(["setting", "contact", "name@example.org"]) == 0
    finally:
        os.umask(usual)
    assert "put 0644 vademecum.env " in kit("provision.sh") and vm.settings.stat().st_mode & 0o777 == 0o644


def test_a_file_that_arrives_in_part_does_not_replace_the_settings(vm, monkeypatch):
    whole, before = vm.inside, vm.settings.read_text()
    monkeypatch.setattr(vm, "inside", lambda words, sent: whole(words, sent and sent[:200]))      # The connection was lost.
    with pytest.raises(host.Stop, match="This step did not finish"):
        host.main(["setting", "contact", "name@example.org"])
    assert vm.settings.read_text() == before and not restarts(vm)


def test_a_line_that_was_written_by_hand_is_read_and_replaced(vm, capsys):
    text = vm.settings.read_text()
    vm.settings.write_text(f'VADEMECUM_SUPPORT_CONTACT=old@example.org\n{text}  VADEMECUM_SUPPORT_CONTACT = "by hand@example.org"\n')
    assert host.main(["setting"]) == 0 and re.search(r"^contact +by hand@example\.org$", capsys.readouterr().out, re.MULTILINE)
    assert host.main(["setting", "contact", "name@example.org"]) == 0
    assert vm.settings.read_text() == f"{text}VADEMECUM_SUPPORT_CONTACT=name@example.org\n"


@pytest.mark.parametrize("at_work", ["moving", "waiting"])
def test_nothing_restarts_the_desk_while_records_are_moved_or_wait_for_the_operator(vm, at_work):
    before = vm.settings.read_text()
    if at_work == "moving":
        vm.fails.add(f"flock --shared --wait 180 {host.DATA}")                # A restore or the library's worker has the lock.
    else:
        (vm.data / ".restored").touch()
    with pytest.raises(host.Stop, match="is not finished. Nothing changed"):
        host.main(["setting", "contact", "name@example.org"])
    assert vm.settings.read_text() == before and not restarts(vm)


@pytest.mark.parametrize("guide", ["hosting.md", "hosted-pilot.md"])
def test_the_guides_name_the_command_and_never_the_file(guide):
    """A slip in an editor would keep the desk off, and nothing would put the old value back."""
    text = (host.ROOT / "docs" / guide).read_text()
    assert all(f"./scripts/host.sh setting {name} " in text for name in ("contact", "terms", "topics")) and "/etc/vademecum" not in text


def test_whoever_approves_the_terms_is_told_the_command_too():
    text = " ".join((host.ROOT / "docs/terms-draft.md").read_text().split())
    assert all(f"`./scripts/host.sh setting {name}`" in text for name in ("contact", "terms")) and "VADEMECUM_" not in text

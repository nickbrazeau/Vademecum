"""Words, the edges of fields and the focus ring stand out from what is behind them, in the light theme and the dark one.

The ratios are worked out from the rules of the style sheets: 4.5 for words, 3 for the rest (WCAG 1.4.3 and 1.4.11).
"""

import re

import pytest
from vademecum.api import records_page
from vademecum_mcp.auth import pages

from tests.mcp_support import REPO_ROOT

WEB = REPO_ROOT / "apps" / "web" / "src"
DESK = (WEB / "styles.css").read_text(encoding="utf-8")
SHEETS = {  # Its rules, the colors most things stand on, and some rules that may not go missing.
    "personal desk": (DESK, ("--paper", "--card"), {"::placeholder color", "textarea border", "*:focus-visible outline"}),
    "hosted desk": (
        DESK + (WEB / "pilot" / "pilot.css").read_text(encoding="utf-8"), ("--paper", "--card"),
        {"::placeholder color", ".pilot .field input border", ".pilot select border", "*:focus-visible outline"}),
    "sign-in pages": (
        re.search("<style>(.*)</style>", pages.page("").body.decode(), re.DOTALL)[1], ("--bg",),
        {"button color", "input[type=password] border", ":focus-visible outline"}),
    "saved records": (records_page.STYLE, ("--bg",), {"body color", "a color"}),
}
DARK = re.compile(r"@media[^{]*\(prefers-color-scheme: dark\) \{((?:[^{}]*\{[^{}]*\})*)\s*\}")
# Left out are the tier labels of the personal product: other rules name the colors they stand on.
WORDS = re.compile(r"(?<!\.tier) color$|(text|label|count) fill$")
EDGES = re.compile(r"(input|textarea|select)(\[[^]]*\])? border$|\.switch-track background$| outline$")


def read(css, dark):
    """What each rule says, by selector. In the dark theme its own rules lie over the others."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    rules = {}
    for part in [DARK.sub("", css), *(DARK.findall(css) if dark else [])]:
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", part):
            for selector in selectors.split(","):
                rules.setdefault(" ".join(selector.split()), {}).update(re.findall(r"([\w-]+):\s*([^;]+)", body))
    return rules


def contrast(*colors):
    """The ratio of two colors written as #rrggbb, from 1 to 21."""
    def light(color):
        parts = [int(color[at:at + 2], 16) / 255 for at in (1, 3, 5)]
        red, green, blue = (part / 12.92 if part <= .04045 else ((part + .055) / 1.055) ** 2.4 for part in parts)
        return .2126 * red + .7152 * green + .0722 * blue + .05

    darker, lighter = sorted(map(light, colors))
    return lighter / darker


def test_the_ratio_is_the_one_the_rule_means():
    assert contrast("#000000", "#ffffff") == pytest.approx(21)
    assert contrast("#767676", "#ffffff") == pytest.approx(4.54, abs=.01)  # The palest gray that passes on white.


@pytest.mark.parametrize("dark", [False, True], ids=["light", "dark"])
@pytest.mark.parametrize("sheet", SHEETS)
def test_words_fields_and_the_focus_ring_stand_out(sheet, dark):
    css, page, needed = SHEETS[sheet]
    rules = read(css, dark)
    tokens = {**rules[":root"], **rules.get(".app.pilot", {})}

    def shade(value):
        """The color in a value such as "1px solid var(--line)". Nothing for one that is mixed, inherited or none."""
        named = re.search(r"(?:^| )(?:var\((--[\w-]+)\)|(#\w{3,6}))$", value.strip())
        color = named and (tokens.get(named[1]) if named[1] else named[2])
        return color and (color if len(color) == 7 else "#" + "".join(digit * 2 for digit in color[1:]))

    behind = [tokens[color] for color in page]
    seen, faint = set(), set()
    for selector, rule in rules.items():
        own = shade(rule.get("background", ""))
        for name, value in rule.items():
            what, painted = f"{selector} {name}", shade(value)
            if WORDS.search(what):  # Faded words are not worked out here, so there may be none. Firefox fades a hint unless told not to.
                faded = "fill-opacity" in rule or rule.get("opacity", "0" if "::placeholder" in selector else "1") != "1"
                weak = faded or painted and any(contrast(painted, color) < 4.5 for color in ([own] if own else behind))
            elif EDGES.search(what):  # One that paints nothing cannot be seen either.
                weak = not painted or any(contrast(painted, color) < 3 for color in behind)
            else:
                continue
            seen.add(what)
            if weak:
                faint.add(what)
    assert not faint
    assert needed <= seen


@pytest.mark.parametrize("dark", [False, True], ids=["light", "dark"])
def test_the_sign_in_pages_wear_the_colors_of_the_desk(dark):
    desk, sign_in = (read(SHEETS[name][0], dark) for name in ("hosted desk", "sign-in pages"))
    tokens = {**desk[":root"], **desk[".app.pilot"]}
    same = {"--fg": "--ink", "--bg": "--paper", "--field": "--card", "--error": "--fail",
            **{name: name for name in ("--muted", "--accent", "--line", "--field-line")}}
    assert {name: sign_in[":root"][name] for name in same} == {name: tokens[named] for name, named in same.items()}

"""Medical pronunciations for the podcasts (feedback of 10 October, ADR 0046): the built-in
list is well formed, the owner's words win, and an install without the dictionary, or a
British voice, still says listed words from the list."""

from __future__ import annotations

import re
from pathlib import Path

from conftest import LOCAL_ORIGIN, refusing_factory
from fastapi.testclient import TestClient
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.model import lexicon, sounds

SYMBOLS = set("AIOWYQTaeiouæɑɐɒɔəɛɜɪʊʌᵊᵻbdfhjklmnpstvwzðŋɡɹɾʃʒʤʧθˈˌ")


class FakeTokenizer:
    """Stands in for Kokoro's: brackets what espeak would be asked to say."""

    def phonemize(self, text: str, lang: str = "en-us") -> str:
        return f"[{text.strip()}]"


def test_every_built_in_word_is_well_formed() -> None:
    text = Path(lexicon.__file__).with_name("medical_words.tsv").read_text(encoding="utf-8")
    rows = [line.split("\t") for line in text.splitlines() if line and not line.startswith("#")]
    assert len(rows) == len(lexicon.BUILT_IN) > 900 and all(len(row) == 2 for row in rows)
    keys = [sounds._key(word) for word, _ in rows]
    assert len(set(keys)) == len(keys), "one entry per word, whatever its capitals and accents"
    for word, said in rows:
        spoken = sounds.sounds_of(said, lambda text: "?")
        assert set(spoken) <= SYMBOLS, (word, spoken)
        assert spoken.count("ˈ") == (0 if said.startswith("/") else 1), (word, spoken)
    for section in re.split(r"\n# --- .+ ---\n", text)[1:]:
        words = [line.split("\t")[0].casefold() for line in section.strip().splitlines()]
        assert words == sorted(words), "each section is in order, so a word is easy to find"


def test_a_listed_word_is_said_from_the_list_and_the_rest_by_espeak() -> None:
    said = lexicon.spliced(FakeTokenizer(), "A positive Chvostek sign, then Sjögren.", "en-gb")
    assert said == "[A positive] vˈɑstɛk [sign, then] ʃˈOɡɹɪn [.]"
    assert lexicon.spliced(FakeTokenizer(), "Nothing to fix here.", "en-gb") == "[Nothing to fix here.]"
    assert lexicon.spliced(FakeTokenizer(), "the CABG went well", "en-gb") == "[the] kˈæbɪʤ [went well]"


def test_the_owners_words_win_as_a_spelling_or_as_sounds(tmp_path: Path) -> None:
    lexicon.save_owner_entries(tmp_path, {"lisinopril": "LEE sin oh pril", "Kayexalate": "/keɪˈɛksəleɪt/"})
    owner = lexicon.owner_entries(tmp_path)
    assert owner == {"Kayexalate": "/keɪˈɛksəleɪt/", "lisinopril": "LEE sin oh pril"}
    said = lexicon.spliced(FakeTokenizer(), "Give Kayexalate, not lisinopril.", "en-gb", owner)
    assert said == "[Give] kAˈɛksəlAt [, not] lˈisɪnəpɹɪl [.]"


def test_learned_words_give_way_to_the_owners_and_the_built_in_ones(tmp_path: Path) -> None:
    lexicon.save_owner_entries(tmp_path, {"zuranolone": "/zʊˈrænəloʊn/"})
    supplied = [{"word": word, "sounds_like": "BAH bah"} for word in ("zuranolone", "Sjögren", "tradipitant", "ulcus\tmolle", "")]
    assert lexicon.learn(tmp_path, supplied) == 2
    assert lexicon.learned_entries(tmp_path) == {"tradipitant": "BAH bah", "ulcus molle": "BAH bah"}
    said = lexicon.spliced(FakeTokenizer(), "zuranolone tradipitant", "en-gb", lexicon.owner_entries(tmp_path), lexicon.learned_entries(tmp_path))
    assert said == "zʊɹˈænəlOn bˈɑbɑ"


def test_pronunciations_over_the_api(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data", host="127.0.0.1", port=8765, sources_folder_enabled=False)
    with TestClient(create_app(settings, transport_factory=refusing_factory()), base_url=LOCAL_ORIGIN) as client:
        listed = client.get("/api/podcasts/pronunciations").json()
        assert "Sjogren" in listed["built_in"] and listed["yours"] == {}
        saved = client.put("/api/podcasts/pronunciations", json={"entries": {"lisinopril": " lye SIN oh  pril "}}).json()
        assert saved["yours"] == {"lisinopril": "lye SIN oh pril"}
        refused = client.post("/api/podcasts/pronunciations/hear", json={"word": "lisinopril"})
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "no_voices"

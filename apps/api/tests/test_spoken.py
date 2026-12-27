"""ADR 0046: what a podcast line sounds like. Text to plain words, words to sounds, sounds to an MP3.

The voices' real dictionary and speech model are downloads, so a small dictionary
and a stand-in engine are used here.
"""

import json
import math
import os
import re
from importlib import metadata

import pytest
from vademecum.model import kokoro, lexicon, sounds, speech
from vademecum.model.prompts import PODCAST_DEVELOPER
from vademecum.model.speakable import speakable
from vademecum.storage.bundles import BUILD_RULES

# --- text to plain words -------------------------------------------------------------


@pytest.mark.parametrize("written, said", [
    # Doses. A misread decimal or unit is the worst mistake a voice can make.
    ("0.1 units/kg/hr", "zero point one units per kilogram per hour"),
    ("Give 0.5 mg. Then wait.", "Give zero point five milligrams. Then wait."),
    ("0.05 mcg/kg/min", "zero point zero five micrograms per kilogram per minute"),
    (".5 mg", "zero point five milligrams"),
    ("A T-score of −2.5 or lower", "A T score of minus two point five or lower"),
    ("between -1 and -2.5", "between minus one and minus two point five"),
    ("a goal of 0 to –2, or 120 +/-10", "a goal of zero to minus two, or one hundred twenty plus or minus ten"),
    ("30°-45°, in 10%–20%", "thirty to forty five degrees, in ten to twenty percent"),
    ("10 -20 mg", "ten to twenty milligrams"),
    ("1 g IV", "one gram IV"),
    ("2-4 mg/kg q8h", "two to four milligrams per kilogram every eight hours"),
    ("q4-6h PRN", "every four to six hours as needed"),
    ("a 5-mg tablet", "a five milligram tablet"),
    ("1,250 mg", "one thousand two hundred fifty milligrams"),
    ("5 mg BID.", "five milligrams twice daily."),
    ("5 mg b.i.d. with food", "five milligrams twice daily with food"),
    ("1:1000 epinephrine", "one to one thousand epinephrine"),
    ("1/2 tablet", "one half tablet"),
    # Limits and ranges.
    ("K+ < 3.3 mEq/L", "potassium less than three point three milliequivalents per liter"),
    ("SBP ≥ 90 mmHg", "SBP greater than or equal to ninety millimeters of mercury"),
    ("BP 90/60", "BP ninety over sixty"),
    ("eGFR 30-59 mL/min/1.73 m2", "eGFR thirty to fifty nine milliliters per minute per one point seven three square meters"),
    ("ANC <500", "ANC less than five hundred"),
    ("10⁹/L", "ten to the nine per liter"),
    # Decades of a life, a century or a measurement. Any other s is a second.
    ("A woman in her 60s", "A woman in her sixties"), ("In his mid-50s or early 60's", "In his mid fifties or early sixties"),
    ("in their 40s, 50s and 60s", "in their forties, fifties and sixties"), ("Your 40s–60s", "Your forties to sixties"),
    ("the 1990s", "the nineteen nineties"), ("in the 1980s and 90s", "in the nineteen eighties and nineties"),
    ("2010s trials", "twenty tens trials"), ("since the '90s", "since the nineties"),
    ("sodium in the low 120s", "sodium in the low one hundred twenties"), ("glucose in the 200s", "glucose in the two hundreds"),
    ("between the 40s and the 60s", "between the forties and the sixties"), ("ages 40s to 60s", "ages forties to sixties"),
    ("a pressure in the 80s over 40s", "a pressure in the eighties over forties"), ("over the 10s after the shock", "over the ten seconds after the shock"),
    ("Hold for 60 s", "Hold for sixty seconds"), ("Within 10s", "Within ten seconds"), ("30 to 60s", "thirty to sixty seconds"),
    ("in the 60 s after the dose", "in the sixty seconds after the dose"), ("30s-60s", "thirty seconds to sixty seconds"),
    ("after the 30s pause", "after the thirty seconds pause"), ("It binds to the 50S subunit", "It binds to the fifty S subunit"),
    # Letters that look like numbers, and the other way round.
    ("IV fluids", "IV fluids"),
    ("stage IV disease", "stage four disease"),
    ("type II", "type two"),
    ("factor VIIa", "factor seven A"),
    ("CKD stages 3a-5", "CKD stages three A to five"), ("NYHA class II-IV", "NYHA class two to four"),
    ("stage IIIa–IV", "stage three A to four"),
    ("in 2019", "in twenty nineteen"),
    ("the 2nd dose", "the second dose"),
    # Shorthand and names.
    ("S. aureus vs. E. coli", "Staphylococcus aureus versus E coli"),
    ("E. coli O157:H7", "E coli O one fifty seven H seven"),
    ("HbA1c 7.2%", "hemoglobin A one C seven point two percent"),
    ("CHA2DS2-VASc of 2", "CHADS VASc of two"),
    ("HBsAg+", "hepatitis B surface antigen positive"),
    ("TNF-α and β-blockers", "TNF alpha and beta blockers"),
    ("COVID-19", "COVID nineteen"),
    ("TMP/SMX", "TMP SMX"),
    ("**Key point** [3]: `rest`", "Key point: rest"),
])
def test_a_line_is_written_out_in_words(written, said):
    assert speakable(written) == said


@pytest.mark.parametrize("line", [
    "Na⁺ 118 mmol/L → give 3% NaCl 100 mL × 3", "≤10⁻⁹ M", "½ dose @ 08:00", "#1 cause ~40–60% (n=1,204)", "\u202e5 mg\u202c",
    "a_b*c`d|e\\f{g}", "https://example.org/a?b=1&c=2", "€5 £3 ™ ® §4", "😀 95% CI 1.2–3.4; p<0.001", "٣ mg", "１２ mg", "Ⅳ", "x²³",
])
def test_nothing_a_voice_could_misread_is_left(line):
    out = speakable(line)
    assert not re.search(r"[^\w\s.,;:!?…—()']|\d|_", out), out
    assert not re.search(r"\s{2}|^\s|\s$", out)


# --- a sound-alike spelling to sounds ---------------------------------------------------


@pytest.mark.parametrize("spelling, symbols", [
    ("mehr oh PEN em", "mˌɛɹOpˈɛnəm"),
    ("dap uh glih FLOH zin", "dˌæpəɡləflˈOzɪn"),
    ("fyoo ROH suh mide", "fjuɹˈOsəmˌId"),              # the last syllable keeps some weight
    ("uh zith roh MY sin", "əzˌɪθɹOmˈIsɪn"),              # a weak first syllable is not stressed
    ("KAR dee oh", "kˈɑɹdiO"),
    ("SY kloh spor een", "sˈIkləspɔɹˌin"),
    ("van koh MY sin", "vˌæŋkOmˈIsɪn"),
    ("ar ter EYE tiss", "ˌɑɹɾəɹˈIɾɪs"),                   # the soft American t
    ("a tor vuh STAT in", "ətˌɔɹvəstˈætᵊn"),
    ("vice", "vˈIs"),
    ("mase", "mˈAs"),
    ("fluh-kon-uh-ZOHL", "fləkˌɑnəzˈOl"),                 # hyphens part syllables too
    ("dee my uh lin AY shun", "dˌimIəlɪnˈAʃən"),
    ("LEE", "lˈi"),
])
def test_a_spelling_is_read_by_fixed_rules(spelling, symbols):
    assert sounds.respelled(spelling) == symbols


def test_the_spellings_assistants_are_asked_for_are_the_ones_that_are_read():
    vowels = {"ay": "A", "ee": "i", "eye": "I", "oh": "O", "oo": "u", "ow": "W", "oy": "Y", "ah": "ɑ", "aw": "ɔ",
              "eh": "ɛ", "ih": "ɪ", "uh": "ʌ", "er": "ɜɹ"}
    for rules in (BUILD_RULES, PODCAST_DEVELOPER):
        asked = re.search("with the vowels ([a-z, ]+) and ([a-z]+) [(]", rules)
        assert [*asked[1].split(", "), asked[2]] == list(vowels)
        for word, spelling in re.findall(r"[(; ](\w+): '([^']*[A-Z]{2}[^']*)'", rules):
            assert sounds.respelled(spelling) == sounds.respelled(lexicon.BUILT_IN[word]), word
    for vowel, symbol in vowels.items():
        assert sounds.respelled(f"B{vowel.upper()}") == f"b{'ˈ' + symbol}"


def test_any_spelling_of_letters_is_read_or_left_to_espeak():
    for odd in ("BAH", "a", "xyzzy", "Strengths", "ooo", "y", "eye", "QWRTP", "kway", "é-LAN", "'"):
        said = sounds.respelled(odd)
        assert said is None or set(said) <= set(sounds._VOWEL + "bdfhjklmnpstvwzðŋɡɹɾʃʒʤʧθˈˌ"), (odd, said)
    assert sounds.respelled("123") is None and sounds.sounds_of("123", lambda text: f"{text}?") == "123?"


# --- words to sounds ------------------------------------------------------------------

DICTIONARY = {
    "and": "ænd", "is": "ɪz", "of": "ʌv", "not": "nˌɑt", "with": "wɪð", "or": "ɔɹ", "dose": "dˈOs", "patients": "pˈAʃᵊnts",
    "apple": "ˈæpᵊl", "drug": "dɹˈʌɡ", "treat": "tɹˈit", "carry": "kˈæɹi", "stop": "stˈɑp", "plan": "plˈæn", "virus": "vˈIɹəs",
    "present": {"DEFAULT": "pɹˈɛzᵊnt", "VERB": "pɹizˈɛnt"}, "use": {"DEFAULT": "jˈuz", "NOUN": "jˈus", "VERB": "jˈuz"},
    "break": "bɹˈAk", "point": "pˈYnt", "vascular": "vˈæskjələɹ", "reno": "ɹˈinO", "hepatitis": "hˌɛpətˈITəs",
    "in": {"DEFAULT": "ɪn", "None": "ˈɪn"}, "fib": "fˈɪb", "never": "nˈɛvəɹ", "edema": "ədˈimə", "act": "ˈækt",
}


@pytest.fixture
def voices(tmp_path):
    (tmp_path / "us_silver.json").write_text(json.dumps({"edema": "wrong", "drug": "wrong"}))
    (tmp_path / "us_gold.json").write_text(json.dumps(DICTIONARY))
    return tmp_path


@pytest.fixture
def reader(voices):
    guessed = []
    made = sounds.Reader(
        voices, lambda word: guessed.append(word) or "ɡˈɛst",
        program={"MRSA": "MER suh", "Sjögren": "SHOH grin", "edema": "eh DEE muh", "de": "/də/"},
        script={"zuranolone": "zuu RAN oh lohn", "apple": "wrong", "PJP": "PEE jay", "apple drug": "wrong", "drug zuranolone": "DRUG zuu"},
    )
    made.guessed = guessed
    return made


@pytest.mark.parametrize("line, said", [
    # Best source first: this program's list, the dictionary, a script's own spelling.
    ("edema and drug", "ədˈimə ænd dɹˈʌɡ"),
    ("Sjogren's", "ʃˈOɡɹɪnz"),
    ("apple", "ˈæpᵊl"),
    ("zuranolone", "zʊɹˈænəlˌOn"),
    ("apple drug", "ˈæpᵊl dɹˈʌɡ"),            # both known: a script may not change them
    # Initials are said letter by letter, plurals and mixed cases too.
    ("DKA", "dˌikˌAˈA"), ("ACT", "ˌAsˌitˈi"), ("ACT is not act", "ˌAsˌitˈi ɪz nˌɑt ˈækt"), ("PPIs", "pˌipˌiˈIz"),
    ("eGFR", "ˌiʤˌiˌɛfˈɑɹ"), ("PaO", "pˌiˌAˈO"), ("pH", "pˌiˈAʧ"), ("MRSA", "mˈɜɹsə"), ("PJP", "pˈiʤA"),
    # Capitals used for emphasis stay words.
    ("NEVER treat", "nˈɛvəɹ tɹˈit"), ("NOT", "nˌɑt"), ("PATIENTS NEVER STOP THE DRUG", "pˈAʃᵊnts nˈɛvəɹ stˈɑp ðə dɹˈʌɡ"),
    # Endings, prefixes and compounds the dictionary does not list.
    ("treated", "tɹˈiTᵻd"), ("carries", "kˈæɹiz"), ("planning", "plˈænɪŋ"), ("stopped", "stˈɑpt"), ("retreat", "ɹˌitɹˈit"),
    ("antivirus", "ˌæntivˈIɹəs"), ("breakpoint", "bɹˈAkpˌYnt"), ("renovascular", "ɹˌinOvˈæskjələɹ"),
    # Small words change with what follows. "A" can be a letter.
    ("the drug, the apple", "ðə dɹˈʌɡ, ði ˈæpᵊl"), ("to treat", "tə tɹˈit"), ("a drug", "ɐ dɹˈʌɡ"),
    ("hepatitis A", "hˌɛpətˈITəs ˈA"), ("A drug", "ɐ dɹˈʌɡ"), ("A fib", "ˈA fˈɪb"), ("Stop. A drug", "stˈɑp. ɐ dɹˈʌɡ"),
    # A word with two readings.
    ("patients present", "pˈAʃᵊnts pɹizˈɛnt"), ("the present", "ðə pɹˈɛzᵊnt"), ("use of", "jˈuz ʌv"), ("the use", "ðə jˈus"),
    # Pauses are kept, brackets become commas and marks are never doubled.
    ("treat (stop), and plan!", "tɹˈit, stˈɑp, ænd plˈæn!"), ("Stop?! Never…", "stˈɑp? nˈɛvəɹ…"), ("—, treat", "tɹˈit"),
])
def test_words_are_said_from_the_best_source(reader, line, said):
    assert reader.line(line) == said
    assert not reader.guessed


def test_only_an_unknown_word_is_guessed(reader):
    assert reader.line("treat blorfin, not zuranolone") == "tɹˈit ɡˈɛst, nˌɑt zʊɹˈænəlˌOn"
    assert reader.guessed == ["blorfin"]
    assert reader.line("") == reader.line("...") == ""


# --- sounds to an MP3 -------------------------------------------------------------------


class Voice:
    """Stands in for the speech model: a tone per symbol. The second host is recorded far more quietly."""

    class tokenizer:
        phonemize = staticmethod(lambda text, lang: "ɡˈɛst")
        known = staticmethod(lambda said: said)

    def __init__(self):
        self.asked = []

    def create(self, said, voice, speed, is_phonemes):
        import numpy as np

        assert is_phonemes and speed == 1.0
        self.asked.append((voice, said))
        time = np.arange(len(said) * 1200) / kokoro.RATE
        return (0.4 if voice == "af_heart" else 0.02) * np.sin(2 * math.pi * 220 * time), kokoro.RATE


@pytest.fixture
def voice(monkeypatch):
    for package in ("numpy", "kokoro_onnx", "lameenc"):
        pytest.importorskip(package)
    made = Voice()
    monkeypatch.setattr(kokoro.Engine, "get", classmethod(lambda cls, directory: made))
    return made


def loudness(audio):
    return float((audio**2).mean() ** 0.5)


def test_long_lines_are_said_in_stretches_and_both_hosts_are_equally_loud(voice, voices):
    said = "tɹˈit ðə dɹˈʌɡ, ænd plˈæn. " * 40
    first, second = kokoro.voiced(voices, said, "kokoro:af_heart"), kokoro.voiced(voices, said, "am_michael")
    assert {name for name, _ in voice.asked} == {"af_heart", "am_michael"}
    assert all(len(part) <= kokoro.STRETCH for _, part in voice.asked)
    assert " ".join(part for name, part in voice.asked if name == "af_heart") == said.strip()
    assert loudness(first) == pytest.approx(loudness(second), rel=0.02) and abs(first).max() <= kokoro.CEILING
    assert kokoro.voiced(voices, "", "af_heart").size == 0


def test_an_episode_becomes_one_mp3_in_two_voices(voice, voices, tmp_path):
    before = sorted(path.name for path in voices.iterdir())
    lexicon_file = voices / lexicon.LEARNED_FILE
    lexicon_file.write_text("tradipitant\tWRONG\n")
    episode = {
        "lines": [{"speaker": "A", "text": "Treat 2 patients."}, {"speaker": "B", "text": "***"}, {"speaker": "B", "text": "Never tradipitant."}],
        "pronunciations": [{"word": "tradipitant", "sounds_like": "trad IP ih tant"}],
    }
    target = tmp_path / "episode.mp3"
    speech.read_aloud(voices, episode, target)
    assert [name for name, _ in voice.asked] == ["af_heart", "am_michael"]
    assert voice.asked[1][1] == "nˈɛvəɹ tɹædˈɪpətˌænt."            # this script's spelling, not another resident's
    data = target.read_bytes()
    assert data[0] == 0xFF and data[1] & 0xE0 == 0xE0                # an MPEG audio frame
    seconds = sum(len(said) for _, said in voice.asked) * 1200 / kokoro.RATE + speech.LEAD_IN + 2 * speech.BETWEEN_LINES
    assert len(data) * 8 / (speech.KILOBITS * 1000) == pytest.approx(seconds, abs=0.2)
    lexicon_file.unlink()
    assert sorted(path.name for path in voices.iterdir()) == sorted([*before, "episode.mp3"])  # Nothing learned, nothing kept.


def test_an_episode_with_nothing_to_say_is_an_error(voice, voices, tmp_path):
    with pytest.raises(ValueError):
        speech.read_aloud(voices, {"lines": [{"speaker": "A", "text": "***"}], "pronunciations": []}, tmp_path / "x.mp3")


def test_the_speech_engine_tells_its_maker_nothing():
    """ONNX Runtime does unless it is told not to, in the way its own notice describes."""
    pytest.importorskip("kokoro_onnx")
    notice, = (file for file in metadata.files("onnxruntime") if file.name == "Privacy.md")
    switch, value = re.search(r"`(ORT_\w+)=(\w+)`", notice.read_text()).groups()
    assert os.environ[switch] == value


def test_audio_waits_for_every_file_it_needs(tmp_path, monkeypatch):
    pytest.importorskip("kokoro_onnx")
    pytest.importorskip("lameenc")
    (tmp_path / kokoro.ESPEAK_DATA).mkdir()
    for name in (kokoro.MODEL, kokoro.VOICE_PACK, f"{kokoro.ESPEAK_DATA}/phontab", *sounds.DICTIONARY):
        assert not speech.ready(tmp_path)
        (tmp_path / name).touch()
    assert speech.ready(tmp_path)

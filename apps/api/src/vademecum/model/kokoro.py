"""Kokoro: natural on-device voices for the podcasts (ADRs 0027 and 0046).

An open speech model (Apache 2.0) that runs on this machine's own processor
through ONNX Runtime: no service, no key, nothing sent. It is optional. The
package comes from `scripts/voices.sh`, which also downloads the model, the
voices and the pronunciation dictionary once, checked against pinned digests,
into a `voices/` folder. Until then a Mac's own `say` voices are used.
"""

from __future__ import annotations

import importlib.util
import os
import threading
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import lexicon, sounds

if TYPE_CHECKING:
    import numpy as np

# ONNX Runtime tells its maker that it runs, unless this is set before it starts (Privacy.md in its package).
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

MODEL = "kokoro-v1.0.onnx"
VOICE_PACK = "voices-v1.0.bin"
ESPEAK_DATA = "espeak-ng-data"
FILES = (MODEL, VOICE_PACK, ESPEAK_DATA, *sounds.DICTIONARY)
PREFIX = "kokoro:"
RATE = 24000

# English voices, best first within each accent: (id, name, locale).
VOICES = (
    ("af_heart", "Heart", "en_US"),
    ("am_michael", "Michael", "en_US"),
    ("af_bella", "Bella", "en_US"),
    ("am_fenrir", "Fenrir", "en_US"),
    ("af_nicole", "Nicole", "en_US"),
    ("am_puck", "Puck", "en_US"),
    ("af_sarah", "Sarah", "en_US"),
    ("bf_emma", "Emma", "en_GB"),
    ("bm_george", "George", "en_GB"),
    ("bm_fable", "Fable", "en_GB"),
)
DEFAULTS = {"A": PREFIX + "af_heart", "B": PREFIX + "am_michael"}
# Symbols said in one go. Longer runs come out rushed, very short ones flat.
STRETCH = 260
SENTENCE_PAUSE, CLAUSE_PAUSE = 0.3, 0.12
# Each stretch is brought to the same loudness, so neither host is quieter.
LOUDNESS = 0.1
CEILING = 0.95


def voices_dir_for(data_dir: Path) -> Path:
    return data_dir / "voices"


def ready(directory: Path | None) -> bool:
    """The model can speak. The dictionary is separate (`sounds.installed`): older installs lack it."""
    if directory is None:
        return False
    files = (directory / MODEL, directory / VOICE_PACK, directory / ESPEAK_DATA / "phontab")
    return all(path.is_file() for path in files) and importlib.util.find_spec("kokoro_onnx") is not None


def listed(directory: Path | None) -> list[dict[str, str]]:
    if not ready(directory):
        return []
    accent = {"en_US": "US", "en_GB": "UK"}
    return [{"name": PREFIX + vid, "label": f"{name} (Kokoro, {accent[locale]})", "locale": locale} for vid, name, locale in VOICES]


class Engine:
    """One loaded model, shared; loading takes a few seconds."""

    _lock = threading.Lock()
    _loaded: dict[Path, Any] = {}

    @classmethod
    def get(cls, directory: Path) -> Any:
        with cls._lock:
            engine = cls._loaded.get(directory)
            if engine is None:
                from kokoro_onnx import EspeakConfig, Kokoro
                import espeakng_loader

                # espeak keeps its data path in a short fixed buffer: the copy in
                # the voices folder has a short path, the package's own may not.
                config = EspeakConfig(lib_path=espeakng_loader.get_library_path(), data_path=str(directory / ESPEAK_DATA))
                engine = Kokoro(str(directory / MODEL), str(directory / VOICE_PACK), espeak_config=config)
                cls._loaded[directory] = engine
            return engine


def reader(directory: Path, *, script: dict[str, str]) -> sounds.Reader:
    """Says a line word by word: the owner's list and the built-in one first, `script` last."""
    tokenizer = Engine.get(directory).tokenizer
    return sounds.Reader(
        directory, lambda word: tokenizer.phonemize(word, "en-us"),
        program=lexicon.BUILT_IN | lexicon.owner_entries(directory), script=script,
    )


def voiced(directory: Path, said: str, voice: str) -> np.ndarray:
    """Symbols as sound at RATE: a stretch at a time, all equally loud, with a breath between."""
    import numpy as np
    from kokoro_onnx.chunker import pause_after, split_phonemes

    engine = Engine.get(directory)
    voice_id = voice.removeprefix(PREFIX)
    parts: list[np.ndarray] = []
    for stretch in split_phonemes(engine.tokenizer.known(said), STRETCH):
        audio, rate = engine.create(stretch, voice=voice_id, speed=1.0, is_phonemes=True)
        assert rate == RATE
        parts += [_levelled(np.asarray(audio, dtype=np.float32)), np.zeros(int(RATE * pause_after(stretch, SENTENCE_PAUSE, CLAUSE_PAUSE)), np.float32)]
    return np.concatenate(parts[:-1]) if parts else np.zeros(0, dtype=np.float32)


def _levelled(audio: np.ndarray) -> np.ndarray:
    """At one loudness, judged on speech and not on the gaps in it. Rare peaks are rounded, not cut."""
    import numpy as np

    size = RATE // 50
    frames = audio[: audio.size // size * size].reshape(-1, size)
    power = np.sqrt(np.mean(frames**2, axis=1)) if frames.size else np.zeros(1)
    speech = power[power > power.max() / 10]
    if not speech.size:
        return audio
    audio = audio * (LOUDNESS / float(np.sqrt(np.mean(speech**2))))
    knee = 0.75
    over = np.abs(audio) > knee
    audio[over] = np.sign(audio[over]) * (knee + (CEILING - knee) * np.tanh((np.abs(audio[over]) - knee) / (CEILING - knee)))
    return audio


def pcm(audio: np.ndarray) -> bytes:
    import numpy as np

    return (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()


def synth(directory: Path, text: str, voice: str, target: Path, rate: int = RATE) -> None:
    """Speak one line of a personal podcast into a 16-bit mono WAV at `rate`."""
    import numpy as np

    british = voice.removeprefix(PREFIX).startswith("b")
    learned = lexicon.learned_entries(directory)
    if british or not sounds.installed(directory):
        said = lexicon.spliced(Engine.get(directory).tokenizer, text, "en-gb" if british else "en-us", lexicon.owner_entries(directory), learned)
    else:
        said = reader(directory, script=learned).line(text)
    audio = voiced(directory, said, voice)
    if rate != RATE and audio.size:
        positions = np.linspace(0, audio.size - 1, int(audio.size * rate / RATE))
        audio = np.interp(positions, np.arange(audio.size), audio).astype(np.float32)
    with wave.open(str(target), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm(audio))

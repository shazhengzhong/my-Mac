"""Syllable and phoneme breakdown data plus the local phoneme demo voice.

The natural Volcengine voice does not accept isolated phoneme input on the 2.0
voices. For the phonics demonstration we use the human IPA phoneme recordings
under ``data/phonemes`` (Wikimedia Commons; see CREDITS.md). Syllables and the
normal word audio still use the natural Volcengine voice.
"""

from __future__ import annotations

from dataclasses import dataclass
from array import array
import io
from functools import lru_cache
from pathlib import Path
import wave

from services.pronunciation import (
    PhoneticSyllable,
    accent_label,
    ipa_for_word,
    normalize_word,
    phonetic_syllables_for_word,
    syllable_hint,
)


class PhonicsError(Exception):
    """A user-safe phonics demonstration failure."""


@dataclass(frozen=True)
class PhonicsData:
    display_word: str
    normalized_word: str
    syllables: tuple[str, ...]
    phonetic_syllables: tuple[PhoneticSyllable, ...]
    ipa: str
    phonemes: tuple[str, ...]
    accent: str

    @property
    def accent_label(self) -> str:
        return accent_label(self.accent)


_MULTI_PHONEMES = (
    "tʃ",
    "dʒ",
    "aɪ",
    "aʊ",
    "eɪ",
    "oʊ",
    "əʊ",
    "ɔɪ",
    "ɪə",
    "eə",
    "ɛə",
    "ʊə",
    "ɑː",
    "ɔː",
    "ɜː",
    "iː",
    "uː",
    "ər",
    "ɜr",
    "ɑr",
    "ɔr",
    "ɪr",
    "ɛr",
    "ʊr",
)
_STRESS_MARKS = set("ˈˌ")
_PHONEME_DIR = Path(__file__).resolve().parent / "data" / "phonemes"
_HUMAN_GAP_MS = 80
_HUMAN_CROSSFADE_MS = 35
_HUMAN_DEFAULT_CLIP_MS = 300
# Isolated phonemes need tight clipping.  Stops keep only the release so a
# letter card says /p/, not "puh"; affricates keep their short fricative
# release; vowels and diphthongs keep enough length to stay identifiable.
_HUMAN_CLIP_MS = {
    "p": 260,
    "t": 260,
    "k": 260,
    "b": 260,
    "d": 260,
    "g": 260,
    "ɡ": 260,
    "tʃ": 220,
    "dʒ": 260,
    "f": 320,
    "v": 320,
    "θ": 280,
    "ð": 280,
    "s": 320,
    "z": 320,
    "ʃ": 300,
    "ʒ": 300,
    "h": 200,
    "m": 360,
    "n": 360,
    "ŋ": 320,
    "l": 360,
    "ɫ": 360,
    "r": 320,
    "ɹ": 320,
    "ɾ": 260,
    "w": 320,
    "j": 320,
    "i": 450,
    "iː": 450,
    "ɪ": 450,
    "e": 450,
    "ɛ": 450,
    "æ": 450,
    "ʌ": 450,
    "ɑ": 450,
    "ɑː": 450,
    "ɒ": 450,
    "ɔ": 450,
    "ɔː": 450,
    "ʊ": 450,
    "u": 450,
    "uː": 450,
    "ɜː": 450,
    "ɝ": 450,
    "ɝː": 450,
    "ə": 320,
    "ɚ": 380,
    "eɪ": 600,
    "aɪ": 600,
    "aʊ": 600,
    "oʊ": 600,
    "əʊ": 600,
    "ɔɪ": 500,
    "ɪə": 500,
    "eə": 500,
    "ɛə": 500,
    "ʊə": 500,
}
HUMAN_VOICE = "fixed-phonics-ipa"


def syllables_for_word(display_word: str) -> tuple[str, ...]:
    """Return written syllables, or the whole word when no split is useful."""
    word = (display_word or "").strip()
    if not word:
        return ()
    hinted = syllable_hint(word)
    if "·" in hinted:
        parts = tuple(part for part in hinted.split("·") if part)
        if parts and "".join(parts) == word:
            return parts
    return (word,)


def phonemes_for_ipa(ipa: str) -> tuple[str, ...]:
    """Split a broad IPA string into displayable phoneme symbols."""
    cleaned = (ipa or "").strip().strip("/").strip()
    if not cleaned:
        return ()
    cleaned = "".join(
        char for char in cleaned if char not in _STRESS_MARKS
    )
    symbols: list[str] = []
    index = 0
    ordered = sorted(_MULTI_PHONEMES, key=len, reverse=True)
    while index < len(cleaned):
        match = next(
            (candidate for candidate in ordered if cleaned.startswith(candidate, index)),
            None,
        )
        if match:
            symbols.append(match)
            index += len(match)
            continue
        char = cleaned[index]
        if char not in {" ", "/", "ː"}:
            symbols.append(char)
        index += 1
    return tuple(symbols)


def phonics_syllables(display_word: str) -> tuple[str, ...]:
    """Return learner-facing spelling syllables.

    Moby hyphenation follows morphology and gives ``tab·by``.  For phonics
    practice the doubled consonant belongs with the following syllable:
    ``ta`` + ``bby``, so the first ``b`` can be shown as silent.  Only a
    doubled boundary consonant is moved; ordinary ``wa·ter`` stays unchanged.
    """
    parts = list(syllables_for_word(display_word))
    vowels = set("aeiou")
    index = 0
    while index < len(parts) - 1:
        left = parts[index]
        right = parts[index + 1]
        if not (
            len(left) >= 3
            and right
            and left[-1].isalpha()
            and right[0].isalpha()
        ):
            index += 1
            continue
        moved = False
        # A single consonant before a vowel belongs to the next syllable:
        # fam·i·ly -> fa·mi·ly, fort·a -> for·ta.
        if right[0].lower() in vowels and left[-1].lower() not in vowels:
            parts[index] = left[:-1]
            parts[index + 1] = left[-1] + right
            moved = True
        # A doubled consonant keeps its first letter with the next syllable:
        # tab·by -> ta·bby.
        elif left[-1].lower() == right[0].lower():
            parts[index] = left[:-1]
            parts[index + 1] = left[-1] + right
            moved = True
        index += 0 if moved else 1
    return tuple(part for part in parts if part)


def phonics_for_word(display_word: str, accent: str = "us") -> PhonicsData:
    normalized = normalize_word(display_word)
    ipa = ipa_for_word(normalized, accent) or ""
    return PhonicsData(
        display_word=(display_word or "").strip(),
        normalized_word=normalized,
        syllables=phonics_syllables(display_word),
        phonetic_syllables=phonetic_syllables_for_word(normalized, accent),
        ipa=ipa,
        phonemes=phonemes_for_ipa(ipa),
        accent=accent if accent in {"us", "uk"} else "us",
    )


def syllable_audio_text(data: PhonicsData) -> str:
    """Natural-voice text: syllables with pauses, then the whole word."""
    parts = [part for part in data.syllables if part]
    if len(parts) == 1 and parts[0].lower() == data.display_word.lower():
        return f"{parts[0]}."
    parts.append(data.display_word)
    return ". ".join(part for part in parts if part) + "."


# Consonants come from Open Letter Sounds (CC0, purpose-built phonics
# recordings).  Vowels and the remaining consonants are fixed WAVs generated
# once from Azure's IPA engine and stored under ``fixed/<accent>``.  Diphthongs
# stay as single human recordings; only centering/rhotic tokens are composed.
_HUMAN_BASE = {
    "p": "ols/p.wav",
    "b": "ols/b.wav",
    "t": "ols/t.wav",
    "d": "ols/d.wav",
    "k": "ols/k.wav",
    "g": "ols/g.wav",
    "ɡ": "ols/g.wav",
    "f": "ols/f.wav",
    "v": "ols/v.wav",
    "s": "ols/s.wav",
    "z": "ols/z.wav",
    "h": "ols/h.wav",
    "m": "ols/m.wav",
    "n": "ols/n.wav",
    "l": "ols/l.wav",
    "ɫ": "ols/l.wav",
    "r": "ols/r.wav",
    "ɹ": "ols/r.wav",
    "ɾ": "ols/d.wav",
    "w": "ols/w.wav",
    "j": "ols/y.wav",
    "dʒ": "ols/j.wav",
    "eɪ": "diphthong-eɪ.wav",
    "aɪ": "diphthong-aɪ.wav",
    "aʊ": "diphthong-aʊ.wav",
    "oʊ": "diphthong-oʊ.wav",
    "əʊ": "diphthong-əʊ.wav",
    "ɔɪ": "diphthong-ɔɪ.wav",
}
_HUMAN_BY_ACCENT = {
    "us": {
        "æ": "fixed/us/ae.wav",
        "e": "fixed/us/epsilon.wav",
        "ɛ": "fixed/us/epsilon.wav",
        "ɪ": "fixed/us/small-i.wav",
        "i": "fixed/us/i.wav",
        "iː": "fixed/us/i-long.wav",
        "ɑ": "fixed/us/alpha.wav",
        "ɑː": "fixed/us/alpha.wav",
        "ɒ": "fixed/us/alpha.wav",
        "ʌ": "fixed/us/wedge.wav",
        "ʊ": "fixed/us/upsilon.wav",
        "u": "fixed/us/u.wav",
        "uː": "fixed/us/u-long.wav",
        "ɔ": "fixed/us/open-o.wav",
        "ɔː": "fixed/us/open-o-long.wav",
        "ə": "fixed/us/schwa.wav",
        "ɚ": "fixed/us/schwa-r.wav",
        "ɝ": "fixed/us/er.wav",
        "ɝː": "fixed/us/er.wav",
        "ɜː": "fixed/us/er.wav",
        "θ": "fixed/us/theta.wav",
        "ð": "fixed/us/eth.wav",
        "ʃ": "fixed/us/esh.wav",
        "ʒ": "fixed/us/ezh.wav",
        "ŋ": "fixed/us/eng.wav",
        "tʃ": "fixed/us/t-esh.wav",
    },
    "uk": {
        "æ": "fixed/uk/ae.wav",
        "e": "fixed/uk/e.wav",
        "ɛ": "fixed/uk/e.wav",
        "ɪ": "fixed/uk/small-i.wav",
        "i": "fixed/uk/i.wav",
        "iː": "fixed/uk/i-long.wav",
        "ɑ": "fixed/uk/alpha-long.wav",
        "ɑː": "fixed/uk/alpha-long.wav",
        "ʌ": "fixed/uk/wedge.wav",
        "ʊ": "fixed/uk/upsilon.wav",
        "u": "fixed/uk/u.wav",
        "uː": "fixed/uk/u-long.wav",
        "ɔ": "fixed/uk/open-o-long.wav",
        "ɔː": "fixed/uk/open-o-long.wav",
        "ɒ": "fixed/uk/turned-alpha.wav",
        "ə": "fixed/uk/schwa.wav",
        "ɜː": "fixed/uk/open-mid-central.wav",
        "θ": "fixed/uk/theta.wav",
        "ð": "fixed/uk/eth.wav",
        "ʃ": "fixed/uk/esh.wav",
        "ʒ": "fixed/uk/ezh.wav",
        "ŋ": "fixed/uk/eng.wav",
        "tʃ": "fixed/uk/t-esh.wav",
    },
}
_HUMAN_COMPOSITE = {
    "ɪə": ("ɪ", "ə"),
    "eə": ("e", "ə"),
    "ɛə": ("e", "ə"),
    "ʊə": ("ʊ", "ə"),
    "ɑr": ("ɑː", "r"),
    "ɔr": ("ɔː", "r"),
    "ɜr": ("ɜː", "r"),
    "ər": ("ə", "r"),
    "ɪr": ("ɪ", "r"),
    "ɛr": ("e", "r"),
    "ʊr": ("ʊ", "r"),
}


def _human_file(phoneme: str, accent: str) -> str | None:
    if phoneme in _HUMAN_BASE:
        return _HUMAN_BASE[phoneme]
    table = _HUMAN_BY_ACCENT.get(accent) or _HUMAN_BY_ACCENT["us"]
    return table.get(phoneme)


@lru_cache(maxsize=128)
def _load_human_samples(filename: str) -> tuple[array, int]:
    path = _PHONEME_DIR / filename
    if not path.exists():
        raise PhonicsError("真人音素库缺少这个音的录音。")
    try:
        with wave.open(str(path), "rb") as audio:
            channels = audio.getnchannels()
            if channels not in (1, 2) or audio.getsampwidth() != 2:
                raise PhonicsError("真人音素录音格式不支持。")
            samples = array("h")
            samples.frombytes(audio.readframes(audio.getnframes()))
            if channels == 2:
                samples = array(
                    "h",
                    (
                        (samples[index] + samples[index + 1]) // 2
                        for index in range(0, len(samples) - 1, 2)
                    ),
                )
            rate = audio.getframerate()
    except (wave.Error, EOFError) as exc:
        raise PhonicsError("真人音素录音读取失败。") from exc
    return _trim_human_silence(samples, rate), rate


def _trim_human_silence(samples: array, rate: int) -> array:
    """Remove dead air while keeping a short, natural onset and release."""
    if not samples:
        return samples
    peak = max(abs(sample) for sample in samples) or 1
    window = max(1, int(rate * 0.005))
    threshold = peak * 0.02
    active: list[int] = []
    for index in range(0, len(samples) - window + 1, window):
        chunk = samples[index : index + window]
        rms = (sum(sample * sample for sample in chunk) / len(chunk)) ** 0.5
        if rms > threshold:
            active.append(index)
    if not active:
        return samples
    start = max(0, active[0] - int(rate * 0.010))
    end = min(len(samples), active[-1] + window + int(rate * 0.015))
    return array("h", samples[start:end])


def _cap_samples(
    samples: array,
    rate: int,
    max_ms: int | None = None,
) -> array:
    limit = max(1, int(rate * (max_ms or _HUMAN_DEFAULT_CLIP_MS) / 1000))
    samples = array("h", samples[:limit])
    fade = max(1, int(rate * 0.008))
    if len(samples) > fade:
        for index in range(fade):
            factor = (fade - index) / fade
            samples[-1 - index] = int(samples[-1 - index] * factor)
    return samples


def _crossfade(first: array, second: array, rate: int) -> array:
    fade = min(
        len(first),
        len(second),
        max(1, int(rate * _HUMAN_CROSSFADE_MS / 1000)),
    )
    if fade <= 0:
        return first + second
    output = array("h", first[:-fade])
    for index in range(fade):
        blend = (index + 1) / fade
        output.append(
            int(first[-fade + index] * (1 - blend) + second[index] * blend)
        )
    output.extend(second[fade:])
    return output


@lru_cache(maxsize=256)
def _human_phoneme_audio(
    phoneme: str,
    accent: str = "us",
) -> tuple[bytes, int]:
    if phoneme in _HUMAN_COMPOSITE:
        parts = _HUMAN_COMPOSITE[phoneme]
        first_file = _human_file(parts[0], accent)
        second_file = _human_file(parts[1], accent)
        if not first_file or not second_file:
            raise PhonicsError("这个单词含有暂不支持的音素，无法生成示范音。")
        first, rate = _load_human_samples(first_file)
        second, second_rate = _load_human_samples(second_file)
        if rate != second_rate:
            raise PhonicsError("音素录音采样率不一致。")
        samples = _crossfade(
            _cap_samples(first, rate, _HUMAN_CLIP_MS.get(parts[0])),
            _cap_samples(second, rate, _HUMAN_CLIP_MS.get(parts[1])),
            rate,
        )
        samples = _cap_samples(samples, rate, 500)
    else:
        filename = _human_file(phoneme, accent)
        if not filename:
            raise PhonicsError("这个单词含有暂不支持的音素，无法生成示范音。")
        samples, rate = _load_human_samples(filename)
        samples = _cap_samples(
            samples,
            rate,
            _HUMAN_CLIP_MS.get(phoneme),
        )
    return samples.tobytes(), rate


def generate_blended_phoneme_audio(
    data: PhonicsData,
    *,
    crossfade_ms: int = 18,
) -> tuple[bytes, list[dict], int]:
    """Blend human pure phonemes into one fluent phonics stream."""
    if not data.phonemes:
        raise PhonicsError("这个单词还没有音素数据。")
    result: array = array("h")
    rate = 22050
    timings: list[dict] = []
    for index, phoneme in enumerate(data.phonemes):
        audio, sample_rate = _human_phoneme_audio(phoneme, data.accent)
        rate = sample_rate
        samples = array("h")
        samples.frombytes(audio)
        if not result:
            start_sample = 0
            result.extend(samples)
        else:
            fade = min(
                len(result),
                len(samples),
                max(1, int(sample_rate * crossfade_ms / 1000)),
            )
            start_sample = max(0, len(result) - fade)
            for offset in range(fade):
                blend = (offset + 1) / fade
                position = len(result) - fade + offset
                result[position] = int(
                    result[position] * (1 - blend) + samples[offset] * blend
                )
            result.extend(samples[fade:])
        timings.append(
            {
                "word": phoneme,
                "start_ms": int(start_sample / sample_rate * 1000),
                "end_ms": int(len(result) / sample_rate * 1000),
            }
        )
    if not result:
        raise PhonicsError("真人音素音频为空。")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(result.tobytes())
    return buffer.getvalue(), timings, int(len(result) / rate * 1000)


def generate_single_phoneme_audio(
    phoneme: str,
    accent: str = "us",
) -> tuple[bytes, str, int]:
    """Return one human IPA phoneme recording as WAV."""
    audio, rate = _human_phoneme_audio(phoneme, accent)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(audio)
    duration_ms = int(len(audio) / (rate * 2) * 1000)
    return buffer.getvalue(), HUMAN_VOICE, max(1, duration_ms)


def generate_phoneme_audio(data: PhonicsData) -> tuple[bytes, str, int]:
    """Build a WAV from the human phoneme recordings.

    Returns ``(wav_bytes, voice_label, duration_ms)``. The caller appends the
    natural whole-word audio afterwards.
    """
    if not data.phonemes:
        raise PhonicsError("这个单词还没有音素数据。")
    chunks: list[bytes] = []
    sample_rate = 22050
    for phoneme in data.phonemes:
        audio, rate = _human_phoneme_audio(phoneme, data.accent)
        sample_rate = rate
        chunks.append(audio)
        chunks.append(b"\x00" * int(rate * _HUMAN_GAP_MS / 1000) * 2)
    pcm = b"".join(chunks)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(pcm)
    duration_ms = int(len(pcm) / (sample_rate * 2) * 1000)
    return buffer.getvalue(), HUMAN_VOICE, max(1, duration_ms)

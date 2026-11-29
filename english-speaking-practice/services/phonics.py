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
import json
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
_HUMAN_DEFAULT_CLIP_MS = 600
_HUMAN_CLIP_MS: dict[str, int] = {}
HUMAN_VOICE = "fixed-word-ipa"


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



@dataclass(frozen=True)
class LetterGroup:
    """A spelling unit such as ``ur``, ``ll``, ``ow`` or ``a-e``."""

    letters: str
    kind: str
    positions: tuple[int, ...]


_CONSONANT_GRAPHEMES = (
    "tch",
    "dge",
    "sch",
    "sh",
    "ch",
    "th",
    "ph",
    "wh",
    "ck",
    "ng",
    "qu",
    "kn",
    "wr",
    "mb",
    "gn",
    "gh",
)
_VOWEL_GRAPHEMES = (
    "ough",
    "augh",
    "eigh",
    "igh",
    "air",
    "ear",
    "eer",
    "ure",
    "ore",
    "our",
    "oor",
    "are",
    "ere",
    "ire",
    "ai",
    "ay",
    "ee",
    "ea",
    "oa",
    "oe",
    "oo",
    "ou",
    "ow",
    "oi",
    "oy",
    "au",
    "aw",
    "ew",
    "ie",
    "ei",
    "ue",
    "ui",
)
_R_CONTROLLED = ("ar", "er", "ir", "or", "ur", "yr")
_DOUBLE_CONSONANTS = (
    "bb",
    "cc",
    "dd",
    "ff",
    "gg",
    "ll",
    "mm",
    "nn",
    "pp",
    "rr",
    "ss",
    "tt",
    "zz",
)
_SPECIAL_LETTER_GROUPS = {
    "every": (
        ("e", "vowel"),
        ("v", "consonant"),
        ("e", "silent"),
        ("r", "consonant"),
        ("y", "vowel"),
    ),
    "does": (("d", "consonant"), ("o", "vowel"), ("es", "consonant")),
    "doesn't": (
        ("d", "consonant"),
        ("o", "vowel"),
        ("es", "consonant"),
        ("n", "consonant"),
        ("'t", "consonant"),
    ),
}
_VOWEL_PHONEME_INITIALS = set("aeiouæɑɒɔəɛɜɪʊʌɐɚɝ")
_RHOTIC_SINGLE = {
    "ɜr",
    "ɝ",
    "ɜː",
    "ɑr",
    "ɔr",
    "ər",
    "ɪr",
    "ɛr",
    "ʊr",
    "ɑː",
    "ɔː",
    "ɝː",
}


def _is_vowel_phoneme(phoneme: str) -> bool:
    return bool(phoneme) and phoneme[0] in _VOWEL_PHONEME_INITIALS


def _y_is_vowel(word: str, index: int) -> bool:
    if index == 0:
        return False
    if index + 1 >= len(word):
        return True
    return word[index + 1].lower() not in "aeiou"


def letter_groups_for_word(word: str) -> tuple[LetterGroup, ...]:
    """Split a spelling into learner-facing graphemes.

    The cards need units such as ``ur`` (fur/curly), ``ll`` + ``ow``
    (yellow), ``es`` (doesn't) and ``a-e`` (named), not one card per letter.
    """
    cleaned = (word or "").strip()
    if not cleaned:
        return ()
    lower = cleaned.lower().replace("’", "'")
    special = _SPECIAL_LETTER_GROUPS.get(lower)
    if special:
        groups: list[LetterGroup] = []
        cursor = 0
        for letters, kind in special:
            groups.append(
                LetterGroup(
                    letters=cleaned[cursor : cursor + len(letters)],
                    kind=kind,
                    positions=tuple(range(cursor, cursor + len(letters))),
                )
            )
            cursor += len(letters)
        return tuple(groups)

    groups = []
    index = 0
    consumed: set[int] = set()
    while index < len(cleaned):
        if index in consumed:
            index += 1
            continue
        letter = cleaned[index]
        low = letter.lower()
        if low in {"'", "’"}:
            matched = False
            for suffix in ("'t", "'s", "'re", "'ve", "'ll", "'d", "'m"):
                if lower.startswith(suffix, index):
                    groups.append(
                        LetterGroup(
                            letters=cleaned[index : index + len(suffix)],
                            kind="consonant",
                            positions=tuple(
                                range(index, index + len(suffix))
                            ),
                        )
                    )
                    index += len(suffix)
                    matched = True
                    break
            if matched:
                continue
            index += 1
            continue

        # Magic e: vowel + single consonant + e at the end or before d/s.
        if (
            low in "aiou"
            and index + 2 < len(cleaned)
            and cleaned[index + 1].lower() not in "aeiou"
            and cleaned[index + 2].lower() == "e"
        ):
            after = index + 3
            if after == len(cleaned) or (
                after == len(cleaned) - 1
                and cleaned[after].lower() in "ds"
            ):
                groups.append(
                    LetterGroup(
                        letters=f"{cleaned[index]}-e",
                        kind="magic",
                        positions=(index, index + 2),
                    )
                )
                consumed.add(index + 2)
                index += 1
                continue

        matched = False
        for pattern in _CONSONANT_GRAPHEMES:
            if not lower.startswith(pattern, index):
                continue
            if pattern in {"kn", "wr"} and index != 0:
                continue
            if pattern in {"mb", "gn"} and index + len(pattern) != len(lower):
                continue
            groups.append(
                LetterGroup(
                    letters=cleaned[index : index + len(pattern)],
                    kind="silent" if pattern == "gh" else "consonant",
                    positions=tuple(range(index, index + len(pattern))),
                )
            )
            index += len(pattern)
            matched = True
            break
        if matched:
            continue

        for pattern in _VOWEL_GRAPHEMES:
            if lower.startswith(pattern, index):
                groups.append(
                    LetterGroup(
                        letters=cleaned[index : index + len(pattern)],
                        kind="vowel",
                        positions=tuple(range(index, index + len(pattern))),
                    )
                )
                index += len(pattern)
                matched = True
                break
        if matched:
            continue

        for pattern in _R_CONTROLLED:
            if not lower.startswith(pattern, index):
                continue
            after = index + 2
            if after < len(lower):
                following = lower[after]
                if following == "r" or following in "aeiou":
                    continue
            groups.append(
                LetterGroup(
                    letters=cleaned[index : index + 2],
                    kind="rcontrolled",
                    positions=(index, index + 1),
                )
            )
            index += 2
            matched = True
            break
        if matched:
            continue

        for pattern in _DOUBLE_CONSONANTS:
            if lower.startswith(pattern, index):
                groups.append(
                    LetterGroup(
                        letters=cleaned[index : index + 2],
                        kind="consonant",
                        positions=(index, index + 1),
                    )
                )
                index += 2
                matched = True
                break
        if matched:
            continue

        if low == "e" and index == len(cleaned) - 1:
            kind = "silent"
        elif low == "y":
            kind = "consonant" if _y_is_vowel(cleaned, index) is False else "vowel"
        elif low in "aeiou":
            kind = "vowel"
        else:
            kind = "consonant"
        groups.append(
            LetterGroup(
                letters=letter,
                kind=kind,
                positions=(index,),
            )
        )
        index += 1
    return tuple(groups)


def letter_cards_for_word(
    word: str,
    phonemes: tuple[str, ...],
) -> tuple[dict, ...]:
    """Align grapheme groups to the word's phoneme sequence."""
    cards: list[dict] = []
    index = 0
    for group in letter_groups_for_word(word):
        letters = group.letters
        phoneme = ""
        phoneme_index: int | None = None
        if group.kind == "silent" or index >= len(phonemes):
            cards.append(
                {
                    "letter": letters,
                    "phoneme": "",
                    "phoneme_index": None,
                }
            )
            continue

        take = 1
        current = phonemes[index]
        if group.kind == "consonant":
            # A consonant before an inserted schwa is still that consonant:
            # doesn't -> n (the /ə/ is not written) and little -> l.
            if current == "ə":
                index += 1
                if index >= len(phonemes):
                    cards.append(
                        {
                            "letter": letters,
                            "phoneme": "",
                            "phoneme_index": None,
                        }
                    )
                    continue
                current = phonemes[index]
            if _is_vowel_phoneme(current):
                cards.append(
                    {
                        "letter": letters,
                        "phoneme": "",
                        "phoneme_index": None,
                    }
                )
                continue
            if letters.lower() == "x":
                if (
                    index + 1 < len(phonemes)
                    and current == "k"
                    and phonemes[index + 1] == "s"
                ):
                    phoneme = "ks"
                    take = 2
                else:
                    phoneme = current
            elif letters.lower() == "qu":
                if (
                    index + 1 < len(phonemes)
                    and current == "k"
                    and phonemes[index + 1] == "w"
                ):
                    phoneme = "kw"
                    take = 2
                else:
                    phoneme = current
            else:
                phoneme = current
        elif group.kind == "rcontrolled":
            if not _is_vowel_phoneme(current):
                cards.append(
                    {
                        "letter": letters,
                        "phoneme": "",
                        "phoneme_index": None,
                    }
                )
                continue
            if (
                index + 1 < len(phonemes)
                and phonemes[index + 1] == "r"
                and current not in _RHOTIC_SINGLE
            ):
                phoneme = current + "r"
                take = 2
            else:
                phoneme = current
        elif group.kind == "magic":
            if not _is_vowel_phoneme(current):
                cards.append(
                    {
                        "letter": letters,
                        "phoneme": "",
                        "phoneme_index": None,
                    }
                )
                continue
            phoneme = current
        else:  # vowel
            if not _is_vowel_phoneme(current):
                cards.append(
                    {
                        "letter": letters,
                        "phoneme": "",
                        "phoneme_index": None,
                    }
                )
                continue
            phoneme = current

        phoneme_index = index
        cards.append(
            {
                "letter": letters,
                "phoneme": phoneme,
                "phoneme_index": phoneme_index,
            }
        )
        index += take
    return tuple(cards)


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


# The single-phoneme library is cut from the same Azure voice used for words
# and sentences, so blending does not switch speakers.  Consonants/fricatives
# that Azure can pronounce cleanly in isolation are fixed ``fixed/<accent>``
# WAVs; vowels, diphthongs, rhotics, stops and affricates are cut from a
# carrier word by ``scripts/build_word_phonemes.py``.  No human/other voice is
# mixed into the letter cards.
_FIXED_FILES = {
    "f": "f.wav",
    "v": "v.wav",
    "s": "s.wav",
    "z": "z.wav",
    "h": "h.wav",
    "m": "m.wav",
    "n": "n.wav",
    "l": "l.wav",
    "r": "r.wav",
    "w": "w.wav",
    "j": "j.wav",
    "θ": "theta.wav",
    "ð": "eth.wav",
    "ʃ": "esh.wav",
    "ʒ": "ezh.wav",
    "ŋ": "eng.wav",
}


def _word_files(accent: str) -> dict[str, str]:
    path = _PHONEME_DIR / "words" / accent / "sources.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    files: dict[str, str] = {}
    for symbol, entry in data.items():
        filename = entry.get("file") if isinstance(entry, dict) else None
        if filename:
            files[symbol] = f"words/{accent}/{filename}"
    return files


def _accent_table(accent: str) -> dict[str, str]:
    table = {
        symbol: f"fixed/{accent}/{filename}"
        for symbol, filename in _FIXED_FILES.items()
    }
    table.update(_word_files(accent))
    return table


_HUMAN_BY_ACCENT = {
    "us": _accent_table("us"),
    "uk": _accent_table("uk"),
}
# Monophthongs use the neutral isolated IPA clips; diphthongs/rhotics keep the
# natural carrier-word slices (where a single isolated tag can collapse them).
_MONOPHTHONG_FIXED = {
    "us": {
        "æ": "ae.wav",
        "e": "epsilon.wav",
        "ɛ": "epsilon.wav",
        "ɪ": "small-i.wav",
        "i": "i.wav",
        "iː": "i-long.wav",
        "ɑ": "alpha.wav",
        "ɑː": "alpha.wav",
        "ɒ": "alpha.wav",
        "ʌ": "wedge.wav",
        "ʊ": "upsilon.wav",
        "u": "u.wav",
        "uː": "u-long.wav",
        "ɔ": "open-o.wav",
        "ɔː": "open-o-long.wav",
        "ə": "schwa.wav",
        "ɚ": "schwa-r.wav",
        "ɝ": "er.wav",
        "ɝː": "er.wav",
        "ɜː": "er.wav",
    },
    "uk": {
        "æ": "ae.wav",
        "e": "e.wav",
        "ɛ": "e.wav",
        "ɪ": "small-i.wav",
        "i": "i.wav",
        "iː": "i-long.wav",
        "ɑ": "alpha-long.wav",
        "ɑː": "alpha-long.wav",
        "ɒ": "turned-alpha.wav",
        "ʌ": "wedge.wav",
        "ʊ": "upsilon.wav",
        "u": "u.wav",
        "uː": "u-long.wav",
        "ɔ": "open-o-long.wav",
        "ɔː": "open-o-long.wav",
        "ə": "schwa.wav",
        "ɜː": "open-mid-central.wav",
    },
}
for _accent, _table in _HUMAN_BY_ACCENT.items():
    for _symbol, _filename in _MONOPHTHONG_FIXED[_accent].items():
        _table[_symbol] = f"fixed/{_accent}/{_filename}"
for _table in _HUMAN_BY_ACCENT.values():
    if "g" in _table:
        _table["ɡ"] = _table["g"]
    if "r" in _table:
        _table["ɹ"] = _table["r"]
    if "l" in _table:
        _table["ɫ"] = _table["l"]
    if "d" in _table:
        _table["ɾ"] = _table["d"]
    if "ɑ" in _table:
        _table.setdefault("ɒ", _table["ɑ"])
    if "ɑː" in _table:
        _table.setdefault("ɑ", _table["ɑː"])
    if "ɔː" in _table:
        _table.setdefault("ɔ", _table["ɔː"])
    if "ɜː" in _table:
        _table.setdefault("ɝ", _table["ɜː"])
    if "ɝ" in _table:
        _table.setdefault("ɝː", _table["ɝ"])
        _table.setdefault("ɜː", _table["ɝ"])
    if "ɚ" in _table:
        _table.setdefault("ər", _table["ɚ"])
    if "əʊ" in _table:
        _table.setdefault("oʊ", _table["əʊ"])
_HUMAN_COMPOSITE: dict[str, tuple[str, str]] = {}


def _human_file(phoneme: str, accent: str) -> str | None:
    table = _HUMAN_BY_ACCENT.get(accent) or _HUMAN_BY_ACCENT["us"]
    return table.get(phoneme)


# Stops/affricates stay at natural speed.  Other sounds are slowed in the
# browser with pitch preservation until they reach a teaching-friendly length.
_FAST_PHONEMES = {"p", "b", "t", "d", "k", "g", "ɡ", "tʃ", "dʒ", "ɾ"}
_VOWEL_PHONEMES = {
    "i", "iː", "ɪ", "e", "ɛ", "æ", "ʌ", "ɑ", "ɑː", "ɒ",
    "ɔ", "ɔː", "ʊ", "u", "uː", "ɜː",
}
_DIPHTHONG_RHOTIC = {
    "eɪ", "aɪ", "aʊ", "oʊ", "əʊ", "ɔɪ", "ɪə", "eə", "ɛə", "ʊə",
    "ɑr", "ɔr", "ɜr", "ər", "ɪr", "ɛr", "ʊr", "ɚ", "ɝ", "ɝː",
}


def phoneme_audio_filename(phoneme: str, accent: str) -> str | None:
    """Return the fixed WAV filename for a phoneme, if one exists."""
    return _human_file(phoneme, accent)


def phoneme_wav_duration(filename: str) -> float:
    """Return a phoneme WAV's duration in milliseconds without decoding it."""
    path = phoneme_asset_path(filename)
    if path is None:
        return 0.0
    try:
        with wave.open(str(path), "rb") as audio:
            return audio.getnframes() / audio.getframerate() * 1000
    except (wave.Error, OSError):
        return 0.0


def phoneme_playback_rate(
    phoneme: str,
    duration_ms: float | None = None,
) -> float:
    if phoneme in _FAST_PHONEMES:
        return 1.0
    if phoneme == "ə":
        target_ms = 600.0
    elif phoneme in _DIPHTHONG_RHOTIC:
        target_ms = 750.0
    elif phoneme in _VOWEL_PHONEMES:
        target_ms = 650.0
    else:
        target_ms = 700.0
    if duration_ms and duration_ms > 0:
        return round(min(1.0, duration_ms / target_ms), 3)
    return 0.55


def phoneme_asset_path(filename: str) -> Path | None:
    """Resolve a phoneme WAV path, refusing traversal outside the library."""
    if not filename or ".." in filename:
        return None
    root = _PHONEME_DIR.resolve()
    candidate = (root / filename).resolve()
    if root not in candidate.parents:
        return None
    if candidate.suffix.lower() != ".wav" or not candidate.is_file():
        return None
    return candidate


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
    # Fixed files are already trimmed by the build scripts; trimming again
    # would cut quiet consonant releases (especially UK /d/ and /b/).
    return samples, rate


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

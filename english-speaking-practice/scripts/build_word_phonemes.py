"""Build fixed phoneme clips from natural Azure word recordings.

Single phonemes must sound like the same speaker as the sentence/word voice.
This script synthesizes a carrier word, asks Tencent SOE for phone timings,
and cuts the target phone (or a contiguous phone span such as /ɑr/) into a
fixed WAV under ``services/data/phonemes/words/<accent>/``.

Usage:
    .venv/bin/python scripts/build_word_phonemes.py --accent us
    .venv/bin/python scripts/build_word_phonemes.py --accent all --force
"""

from __future__ import annotations

import argparse
import array
import json
import math
import os
from pathlib import Path
import sys
import wave

import django


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from services.assessment import get_assessor  # noqa: E402
from services.tts import get_tts_provider  # noqa: E402

TARGET_RATE = 22_050
PEAK = 26_868
OUTPUT = ROOT / "services" / "data" / "phonemes" / "words"

# symbol -> (carrier word, SOE phone labels, mode, max ms)
# mode: "one" (first matching phone), "span" (first label through last label),
# "first" (first phone in the word).
US = {
    "p": ("pot", ("p",), "one", 300),
    "b": ("bat", ("b",), "one", 300),
    "t": ("top", ("t",), "one", 300),
    "d": ("dog", ("d",), "one", 300),
    "k": ("cat", ("k",), "one", 300),
    "g": ("goat", ("g",), "one", 300),
    "tʃ": ("chip", ("ch",), "one", 300),
    "dʒ": ("jump", ("jh",), "one", 300),
    "æ": ("cat", ("ae",), "one", 450),
    "ɛ": ("bed", ("eh",), "one", 450),
    "e": ("bed", ("eh",), "one", 450),
    "ɪ": ("sit", ("ih",), "one", 450),
    "i": ("see", ("iy",), "one", 450),
    "iː": ("see", ("iy",), "one", 450),
    "ɑ": ("father", ("aa",), "one", 450),
    "ɑː": ("father", ("aa",), "one", 450),
    "ʌ": ("cup", ("ah",), "one", 450),
    "ʊ": ("book", ("uh",), "one", 450),
    "u": ("food", ("uw",), "one", 450),
    "uː": ("food", ("uw",), "one", 450),
    "ɔ": ("dog", ("ao",), "one", 450),
    "ɔː": ("dog", ("ao",), "one", 450),
    "ə": ("about", ("ah",), "first", 320),
    "ɚ": ("water", ("er",), "one", 400),
    "ɝ": ("bird", ("er",), "one", 400),
    "ɜr": ("fur", ("er",), "one", 450),
    "ər": ("water", ("er",), "one", 380),
    "eɪ": ("say", ("ey",), "one", 600),
    "aɪ": ("my", ("ay",), "one", 600),
    "aʊ": ("now", ("aw",), "one", 550),
    "oʊ": ("go", ("ow",), "one", 550),
    "əʊ": ("go", ("ow",), "one", 550),
    "ɔɪ": ("boy", ("oy",), "one", 550),
    "ɑr": ("car", ("aa", "r"), "span", 550),
    "ɔr": ("for", ("ao", "r"), "span", 550),
    "ɪr": ("here", ("ih", "r"), "span", 550),
    "ɛr": ("air", ("eh", "r"), "span", 600),
    "ʊr": ("tour", ("uh", "r"), "span", 500),
    "ɪə": ("here", ("ih", "r"), "span", 550),
    "eə": ("air", ("eh", "r"), "span", 600),
    "ʊə": ("tour", ("uh", "r"), "span", 500),
}
UK = {
    "p": ("pot", ("p",), "one", 300),
    "b": ("bat", ("b",), "one", 300),
    "t": ("top", ("t",), "one", 300),
    "d": ("dog", ("d",), "one", 300),
    "k": ("cat", ("k",), "one", 300),
    "g": ("goat", ("g",), "one", 300),
    "tʃ": ("chip", ("ch",), "one", 300),
    "dʒ": ("jump", ("jh",), "one", 300),
    "æ": ("cat", ("ae",), "one", 450),
    "e": ("bed", ("eh",), "one", 450),
    "ɛ": ("bed", ("eh",), "one", 450),
    "ɪ": ("sit", ("ih",), "one", 450),
    "i": ("see", ("iy",), "one", 450),
    "iː": ("see", ("iy",), "one", 450),
    "ɑ": ("car", ("aa",), "one", 450),
    "ɑː": ("car", ("aa",), "one", 450),
    "ɒ": ("hot", ("aa",), "one", 450),
    "ɔ": ("law", ("ao",), "one", 450),
    "ɔː": ("law", ("ao",), "one", 450),
    "ʊ": ("book", ("uh",), "one", 450),
    "u": ("food", ("uw",), "one", 450),
    "uː": ("food", ("uw",), "one", 450),
    "ʌ": ("cup", ("ah",), "one", 450),
    "ɜː": ("bird", ("er",), "one", 450),
    "ə": ("about", ("ah",), "first", 320),
    "əʊ": ("go", ("ow",), "one", 550),
    "eɪ": ("say", ("ey",), "one", 600),
    "aɪ": ("my", ("ay",), "one", 600),
    "aʊ": ("now", ("aw",), "one", 550),
    "ɔɪ": ("boy", ("oy",), "one", 550),
    "ɪə": ("here", ("ih", "r"), "span", 500),
    "eə": ("air", ("eh", "r"), "span", 550),
    "ʊə": ("tour", ("uh", "r"), "span", 450),
}
TABLES = {"us": US, "uk": UK}


def _read_wav(path: Path) -> tuple[array.array, int]:
    with wave.open(str(path), "rb") as source:
        channels = source.getnchannels()
        width = source.getsampwidth()
        rate = source.getframerate()
        frames = source.readframes(source.getnframes())
    if width != 2:
        raise SystemExit(f"{path} is not 16-bit PCM")
    samples = array.array("h")
    samples.frombytes(frames)
    if channels == 2:
        samples = array.array(
            "h",
            (
                (samples[index] + samples[index + 1]) // 2
                for index in range(0, len(samples) - 1, 2)
            ),
        )
    return samples, rate


def _resample(samples: array.array, rate: int) -> array.array:
    if rate == TARGET_RATE:
        return samples
    output = array.array("h")
    ratio = rate / TARGET_RATE
    for index in range(int(len(samples) * TARGET_RATE / rate)):
        position = index * ratio
        left = int(position)
        fraction = position - left
        value = (
            samples[left]
            if left + 1 >= len(samples)
            else samples[left] * (1 - fraction) + samples[left + 1] * fraction
        )
        output.append(int(max(-32768, min(32767, value))))
    return output


def _slice(
    samples: array.array,
    rate: int,
    start_ms: int,
    end_ms: int,
    max_ms: int,
) -> array.array:
    start = max(0, int((start_ms - 3) * rate / 1000))
    end = min(
        len(samples),
        int((end_ms + 8) * rate / 1000),
        start + int(max_ms * rate / 1000),
    )
    if end <= start:
        raise SystemExit("empty phone span")
    result = array.array("h", samples[start:end])
    result = _resample(result, rate)
    fade_in = max(1, int(TARGET_RATE * 0.008))
    fade_out = max(1, int(TARGET_RATE * 0.020))
    for index in range(min(fade_in, len(result))):
        result[index] = int(result[index] * (index + 1) / fade_in)
    for index in range(min(fade_out, len(result))):
        result[-1 - index] = int(
            result[-1 - index] * (index + 1) / fade_out
        )
    peak = max(abs(sample) for sample in result) or 1
    return array.array(
        "h", (int(sample * PEAK / peak) for sample in result)
    )


def _find_span(
    phones: list[dict],
    labels: tuple[str, ...],
    mode: str,
) -> tuple[int, int] | None:
    cleaned = [
        (str(phone.get("Phone") or "").strip().lower().rstrip("012"), phone)
        for phone in phones
    ]
    if mode == "first":
        if not cleaned:
            return None
        phone = cleaned[0][1]
        return int(phone["MemBeginTime"]), int(phone["MemEndTime"])
    if mode == "span":
        first = next(
            (
                index
                for index, (label, _phone) in enumerate(cleaned)
                if label == labels[0]
            ),
            None,
        )
        if first is None:
            return None
        last = next(
            (
                index
                for index in range(len(cleaned) - 1, first - 1, -1)
                if cleaned[index][0] == labels[-1]
            ),
            None,
        )
        if last is None:
            return None
        return (
            int(cleaned[first][1]["MemBeginTime"]),
            int(cleaned[last][1]["MemEndTime"]),
        )
    for label, phone in cleaned:
        if label in labels:
            return int(phone["MemBeginTime"]), int(phone["MemEndTime"])
    return None


def build_accent(accent: str, force: bool) -> None:
    provider = get_tts_provider(accent)
    output = OUTPUT / accent
    output.mkdir(parents=True, exist_ok=True)
    sources: dict[str, dict] = {}
    for symbol, (word, labels, mode, max_ms) in TABLES[accent].items():
        stem = "p" + "_".join(f"{ord(char):x}" for char in symbol)
        target = output / f"{stem}.wav"
        meta = {
            "symbol": symbol,
            "word": word,
            "labels": labels,
            "mode": mode,
        }
        if target.exists() and not force:
            sources[symbol] = {**meta, "file": target.name, "cached": True}
            print(f"{accent} {symbol}: exists")
            continue
        result = provider.synthesize(word, speed="word", style="carrier")
        raw_path = output / f".{stem}.raw.wav"
        raw_path.write_bytes(result.data)
        assessment = get_assessor().assess(word, result.data)
        words = assessment.detail.get("words") or []
        phones = words[0].get("PhoneInfos") if words else []
        span = _find_span(phones, labels, mode) if phones else None
        if span is None:
            print(f"{accent} {symbol}: no SOE span for {word} {labels}")
            raw_path.unlink(missing_ok=True)
            continue
        samples, rate = _read_wav(raw_path)
        samples = _slice(samples, rate, span[0], span[1], max_ms)
        with wave.open(str(target), "wb") as destination:
            destination.setnchannels(1)
            destination.setsampwidth(2)
            destination.setframerate(TARGET_RATE)
            destination.writeframes(samples.tobytes())
        raw_path.unlink(missing_ok=True)
        sources[symbol] = {
            **meta,
            "file": target.name,
            "start_ms": span[0],
            "end_ms": span[1],
            "duration_ms": round(len(samples) / TARGET_RATE * 1000),
        }
        print(
            f"{accent} {symbol}: {word} {span[0]}-{span[1]}ms "
            f"-> {len(samples) / TARGET_RATE:.3f}s"
        )
    (output / "sources.json").write_text(
        json.dumps(sources, ensure_ascii=False, indent=1)
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--accent", choices=("us", "uk", "all"), default="all")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    accents = ("us", "uk") if args.accent == "all" else (args.accent,)
    for accent in accents:
        build_accent(accent, args.force)


if __name__ == "__main__":
    main()

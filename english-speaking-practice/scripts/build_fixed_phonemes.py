"""Build the fixed Azure IPA phoneme WAVs used by the word card.

The app does not call Azure for single phonemes at playback time.  This script
is run once (or when the phoneme inventory changes) to render the missing
vowels/consonants into ``services/data/phonemes/fixed/<accent>/``.

Usage:
    .venv/bin/python scripts/build_fixed_phonemes.py --accent us
    .venv/bin/python scripts/build_fixed_phonemes.py --accent all --force
"""

from __future__ import annotations

import argparse
import array
import math
import os
from pathlib import Path
import sys
import wave
from xml.sax.saxutils import escape, quoteattr

import django


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from services.tts import get_tts_provider  # noqa: E402

TARGET_RATE = 22_050
PEAK = 26_868

# symbol -> (stable file stem, maximum length in ms)
US = {
    "f": ("f", 260),
    "v": ("v", 240),
    "s": ("s", 240),
    "z": ("z", 240),
    "h": ("h", 200),
    "m": ("m", 300),
    "n": ("n", 300),
    "l": ("l", 280),
    "r": ("r", 260),
    "w": ("w", 260),
    "j": ("j", 260),
    "æ": ("ae", 380),
    "ɛ": ("epsilon", 380),
    "ɪ": ("small-i", 360),
    "i": ("i", 380),
    "iː": ("i-long", 420),
    "ɑ": ("alpha", 400),
    "ʌ": ("wedge", 360),
    "ʊ": ("upsilon", 360),
    "u": ("u", 380),
    "uː": ("u-long", 420),
    "ɔ": ("open-o", 400),
    "ɔː": ("open-o-long", 420),
    "ə": ("schwa", 260),
    "ɚ": ("schwa-r", 340),
    "ɝ": ("er", 340),
    "θ": ("theta", 240),
    "ð": ("eth", 280),
    "ʃ": ("esh", 300),
    "ʒ": ("ezh", 300),
    "ŋ": ("eng", 320),
    "tʃ": ("t-esh", 200),
}
UK = {
    "f": ("f", 260),
    "v": ("v", 240),
    "s": ("s", 240),
    "z": ("z", 240),
    "h": ("h", 200),
    "m": ("m", 300),
    "n": ("n", 300),
    "l": ("l", 280),
    "r": ("r", 260),
    "w": ("w", 260),
    "j": ("j", 260),
    "æ": ("ae", 380),
    "e": ("e", 360),
    "ɪ": ("small-i", 360),
    "i": ("i", 380),
    "iː": ("i-long", 420),
    "ɑː": ("alpha-long", 420),
    "ɒ": ("turned-alpha", 380),
    "ɔː": ("open-o-long", 420),
    "ʊ": ("upsilon", 360),
    "u": ("u", 380),
    "uː": ("u-long", 420),
    "ʌ": ("wedge", 360),
    "ɜː": ("open-mid-central", 420),
    "ə": ("schwa", 260),
    "θ": ("theta", 240),
    "ð": ("eth", 280),
    "ʃ": ("esh", 300),
    "ʒ": ("ezh", 300),
    "ŋ": ("eng", 320),
    "tʃ": ("t-esh", 200),
}
TABLES = {"us": US, "uk": UK}
OUTPUT = ROOT / "services" / "data" / "phonemes" / "fixed"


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


def _trim(samples: array.array, max_ms: int) -> array.array:
    peak = max(abs(sample) for sample in samples) or 1
    window = max(1, int(TARGET_RATE * 0.005))
    active: list[int] = []
    for index in range(0, len(samples) - window + 1, window):
        chunk = samples[index : index + window]
        rms = (sum(sample * sample for sample in chunk) / len(chunk)) ** 0.5
        if rms > peak * 0.02:
            active.append(index)
    if not active:
        raise SystemExit("no active audio found")
    start = max(0, active[0] - int(TARGET_RATE * 0.010))
    end = min(
        len(samples),
        active[-1] + window + int(TARGET_RATE * 0.015),
        start + int(TARGET_RATE * max_ms / 1000),
    )
    samples = array.array("h", samples[start:end])
    fade_in = max(1, int(TARGET_RATE * 0.008))
    fade_out = max(1, int(TARGET_RATE * 0.020))
    for index in range(min(fade_in, len(samples))):
        samples[index] = int(samples[index] * (index + 1) / fade_in)
    for index in range(min(fade_out, len(samples))):
        samples[-1 - index] = int(
            samples[-1 - index] * (index + 1) / fade_out
        )
    peak = max(abs(sample) for sample in samples) or 1
    return array.array(
        "h", (int(sample * PEAK / peak) for sample in samples)
    )


def build_accent(accent: str, force: bool) -> None:
    provider = get_tts_provider(accent)
    language = "en-GB" if provider.voice.startswith("en-GB") else "en-US"
    output = OUTPUT / accent
    output.mkdir(parents=True, exist_ok=True)
    for symbol, (stem, max_ms) in TABLES[accent].items():
        target = output / f"{stem}.wav"
        if target.exists() and not force:
            print(f"{accent} {symbol}: exists")
            continue
        ssml = (
            '<speak version="1.0" '
            'xmlns="http://www.w3.org/2001/10/synthesis" '
            f'xml:lang="{language}">'
            f"<voice name={quoteattr(provider.voice)}>"
            f'<phoneme alphabet="ipa" ph={quoteattr(symbol)}>'
            f"{escape(symbol)}</phoneme></voice></speak>"
        )
        result = provider.synthesize_ipa_ssml(
            ssml,
            speed="word",
            style="fixed-phoneme",
        )
        temporary = output / f".{stem}.tmp.wav"
        temporary.write_bytes(result.data)
        samples, rate = _read_wav(temporary)
        samples = _trim(_resample(samples, rate), max_ms)
        with wave.open(str(target), "wb") as destination:
            destination.setnchannels(1)
            destination.setsampwidth(2)
            destination.setframerate(TARGET_RATE)
            destination.writeframes(samples.tobytes())
        temporary.unlink()
        print(
            f"{accent} {symbol}: {target.name} "
            f"({len(samples) / TARGET_RATE:.3f}s)"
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

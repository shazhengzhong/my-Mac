"""Create longer teaching-length versions of the fixed phoneme clips.

The Azure word slices are natural but short (many are 0.1-0.3 s).  For the
phonics sequence we hold continuous sounds and vowels longer, while keeping
stops/affricates clipped.  The originals stay untouched under ``fixed`` and
``words``; this script mirrors them under ``long/``.

- steady sounds (vowels, fricatives, nasals, l, schwa): loop the middle with a
  short crossfade;
- moving sounds (diphthongs, rhotics, glides, stops, affricates): time-stretch
  with ffmpeg atempo (pitch preserved).

Usage:
    .venv/bin/python scripts/lengthen_phonemes.py
    .venv/bin/python scripts/lengthen_phonemes.py --force
"""

from __future__ import annotations

import argparse
import array
import os
from pathlib import Path
import shutil
import subprocess
import sys
import wave

import django


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from services.phonics import _HUMAN_BY_ACCENT, _PHONEME_DIR  # noqa: E402

STOPS = {"p", "b", "t", "d", "k", "g", "ɡ", "ɾ"}
AFFRICATES = {"tʃ", "dʒ"}
DIPHTHONGS = {"eɪ", "aɪ", "aʊ", "oʊ", "əʊ", "ɔɪ", "ɪə", "eə", "ʊə"}
RHOTICS = {"ɑr", "ɔr", "ɜr", "ər", "ɪr", "ɛr", "ʊr", "ɚ", "ɝ", "ɝː"}
GLIDES = {"w", "j"}
SCHWA = {"ə"}
FRICATIVES = {"f", "v", "θ", "ð", "s", "z", "ʃ", "ʒ", "h"}
NASALS = {"m", "n", "ŋ", "l", "ɫ"}
LIQUID_R = {"r", "ɹ"}


def _target(symbol: str) -> tuple[int, str]:
    if symbol in STOPS:
        return 160, "atempo"
    if symbol in AFFRICATES:
        return 250, "atempo"
    if symbol in DIPHTHONGS or symbol in RHOTICS or symbol in LIQUID_R:
        return 800, "atempo"
    if symbol in GLIDES:
        return 500, "atempo"
    if symbol in SCHWA:
        return 500, "loop"
    if symbol in FRICATIVES:
        return 700, "loop"
    if symbol in NASALS:
        return 800, "loop"
    return 700, "loop"


def _read(path: Path) -> tuple[array.array, int]:
    with wave.open(str(path), "rb") as source:
        if source.getsampwidth() != 2:
            raise SystemExit(f"{path} is not 16-bit PCM")
        rate = source.getframerate()
        channels = source.getnchannels()
        samples = array.array("h")
        samples.frombytes(source.readframes(source.getnframes()))
    if channels == 2:
        samples = array.array(
            "h",
            (
                (samples[i] + samples[i + 1]) // 2
                for i in range(0, len(samples) - 1, 2)
            ),
        )
    return samples, rate


def _write(path: Path, samples: array.array, rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(samples.tobytes())


def _loop_extend(samples: array.array, rate: int, target_ms: int) -> array.array:
    target = max(1, int(rate * target_ms / 1000))
    if len(samples) >= target:
        return array.array("h", samples[:target])
    start = int(len(samples) * 0.30)
    end = int(len(samples) * 0.80)
    loop = array.array("h", samples[start:end])
    if len(loop) < int(rate * 0.05):
        loop = array.array("h", samples)
    output = array.array("h", samples[:end])
    fade = min(len(loop), max(1, int(rate * 0.035)))
    while len(output) < target:
        tail = array.array("h", output[-fade:])
        for index in range(fade):
            blend = (index + 1) / fade
            output[-fade + index] = int(
                tail[index] * (1 - blend) + loop[index] * blend
            )
        output.extend(loop[fade:])
    output = array.array("h", output[:target])
    fade_out = min(len(output), max(1, int(rate * 0.030)))
    for index in range(fade_out):
        output[-1 - index] = int(
            output[-1 - index] * (index + 1) / fade_out
        )
    return output


def _atempo_filter(factor: float) -> str:
    factors: list[float] = []
    while factor < 0.5:
        factors.append(0.5)
        factor /= 0.5
    factors.append(factor)
    return ",".join(f"atempo={value:.5f}" for value in factors)


def _atempo(source: Path, target: Path, target_ms: int) -> None:
    with wave.open(str(source), "rb") as audio:
        duration_ms = audio.getnframes() / audio.getframerate() * 1000
    factor = min(1.0, duration_ms / target_ms)
    target.parent.mkdir(parents=True, exist_ok=True)
    if factor >= 0.995:
        shutil.copyfile(source, target)
        return
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg is required for atempo stretching")
    subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-filter:a",
            _atempo_filter(factor),
            "-ar",
            "22050",
            "-ac",
            "1",
            str(target),
        ],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    # One source file may serve several symbols; keep the longest target.
    sources: dict[str, tuple[int, str]] = {}
    for table in _HUMAN_BY_ACCENT.values():
        for symbol, source in table.items():
            target, mode = _target(symbol)
            previous = sources.get(source)
            if previous is None or target > previous[0]:
                sources[source] = (target, mode)
            elif previous[1] != mode and mode == "atempo":
                sources[source] = (previous[0], "atempo")
    for source, (target_ms, mode) in sorted(sources.items()):
        source_path = _PHONEME_DIR / source
        if not source_path.exists():
            print(f"missing source: {source}")
            continue
        output_path = _PHONEME_DIR / "long" / source
        if output_path.exists() and not args.force:
            print(f"exists: {source}")
            continue
        if mode == "loop":
            samples, rate = _read(source_path)
            samples = _loop_extend(samples, rate, target_ms)
            _write(output_path, samples, rate)
            print(
                f"loop {source} -> {len(samples) / rate:.3f}s"
            )
        else:
            _atempo(source_path, output_path, target_ms)
            with wave.open(str(output_path), "rb") as result:
                print(
                    f"atempo {source} -> "
                    f"{result.getnframes() / result.getframerate():.3f}s"
                )


if __name__ == "__main__":
    main()

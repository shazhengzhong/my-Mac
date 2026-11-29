# Fixed IPA phoneme library

This directory contains the fixed WAV files used by the word-card letter/phoneme
cards. Playback reads these files; it does not synthesize phonemes at runtime.

- **Consonants** (`ols/`): Open Letter Sounds, CC0, voice `marin`. Purpose-built
  phonics recordings: stops are clipped without an added "uh", continuants are held.
- **Vowels and remaining consonants** (`fixed/us/`, `fixed/uk/`): fixed WAVs
  generated once from Azure AI Speech (`en-US-AriaNeural` / `en-GB-SoniaNeural`).
  These are AI-generated voices, disclosed in `CREDITS.md`. Regenerate with
  `scripts/build_fixed_phonemes.py`.
- **Diphthongs** (`diphthong-*.wav`): single human recordings from Lingua Libre /
  Wikimedia Commons, never two vowels spliced together.
- Rhotic and centering combinations are composed from the fixed vowel + `/r/`
  recordings at runtime.
- The older Yun-lab7/Commons files are kept for traceability but are not used by
  the primary mapping.

All files are mono 22,050 Hz 16-bit WAV, trimmed, faded and peak-normalized.
See `CREDITS.md` for per-file source and license information.

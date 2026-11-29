# Fixed IPA phoneme library

This directory contains the fixed WAV files used by the word-card letter/phoneme
cards. Playback reads these files; it does not synthesize phonemes at runtime.

- **One voice per accent.** Everything is cut from the Azure AI Speech voice used
  for words/sentences (`en-US-AriaNeural` / `en-GB-SoniaNeural`), so blending does
  not switch between human and AI speakers.
- `words/us/`, `words/uk/`: stops, affricates, vowels, diphthongs and rhotics cut
  from natural carrier words. A rhotic/diphthong is one contiguous span, not two
  vowels spliced together. Source words/timings are in `words/<accent>/sources.json`.
- `fixed/us/`, `fixed/uk/`: isolated IPA phonemes used where a short isolated clip
  is cleaner (f/v/s/z/h/m/n/l/r/w/j, θ/ð/ʃ/ʒ/ŋ).
- **AI-generated voice disclosure:** these are Azure-synthesized voices, not human
  recordings. Regenerate with `scripts/build_fixed_phonemes.py` and
  `scripts/build_word_phonemes.py`.
- The older Open Letter Sounds, Lingua Libre and Yun-lab7/Commons files are kept
  for traceability but are not used by the primary mapping.
- All files are mono 22,050 Hz 16-bit WAV, trimmed, faded and peak-normalized.

See `CREDITS.md` for per-source/license details.

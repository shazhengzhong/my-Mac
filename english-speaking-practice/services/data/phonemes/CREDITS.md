# Fixed IPA phoneme library

The primary letter-card library is a fixed set of mono 22,050 Hz WAVs cut from
**one Azure AI Speech voice per accent** (`en-US-AriaNeural` / `en-GB-SoniaNeural`),
the same voice used for whole-word and sentence audio:

- `words/us/`, `words/uk/`: stops, affricates, vowels, diphthongs and rhotics cut
  from a natural carrier word. The cut is a single contiguous phone span (for
  example `/ɜr/` from "fur", `/eɪ/` from "say", `/ər/` from "water"), not a
  splice of separate vowels. Source word/timings are in `words/<accent>/sources.json`.
- `fixed/us/`, `fixed/uk/`: isolated IPA phonemes for f/v/s/z/h/m/n/l/r/w/j and
  θ/ð/ʃ/ʒ/ŋ, where a short isolated clip is cleaner than a word cut.
- Playback reads these stored WAVs; it does **not** call TTS.
- **AI-generated voice disclosure:** these files are synthesized by Azure AI
  Speech, not recordings of a human speaker. Azure paid-tier output-use terms
  apply. Regenerate with `scripts/build_fixed_phonemes.py` and
  `scripts/build_word_phonemes.py`.
- The older Open Letter Sounds, Lingua Libre and Yun-lab7/Commons files are kept
  for traceability but are **not used by the primary mapping**. They were the
  source of the inconsistent human/AI voice switching.

## Historical Yun-lab7/Commons recordings (reference only)

These files remain in the repository for traceability but are not referenced by the primary
phoneme mapping.

| File | IPA keys | Description | Author | License | Source |
| --- | --- | --- | --- | --- | --- |
| `voiceless-bilabial-plosive.wav` | p | Voiceless bilabial plosive | Joni~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiceless_bilabial_plosive.ogg |
| `voiced-bilabial-plosive.wav` | b | Voiced bilabial plosive | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiced_bilabial_plosive.ogg |
| `voiceless-alveolar-plosive.wav` | t | Voiceless alveolar plosive | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiceless_alveolar_plosive.ogg |
| `voiced-alveolar-plosive.wav` | d | Voiced alveolar plosive | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiced_alveolar_plosive.ogg |
| `voiceless-palato-alveolar-affricate.wav` | tʃ | Voiceless palato-alveolar affricate | Peter Isotalo | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiceless_palato-alveolar_affricate.ogg |
| `voiced-palato-alveolar-affricate.wav` | dʒ | Voiced palato-alveolar affricate | The original uploader was Octane at English Wikipedia. | Public domain | https://commons.wikimedia.org/wiki/File:Voiced_palato-alveolar_affricate.ogg |
| `voiceless-velar-plosive.wav` | k | Voiceless velar plosive | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiceless_velar_plosive.ogg |
| `voiced-velar-plosive.wav` | ɡ | Voiced velar plosive | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiced_velar_plosive.ogg |
| `voiceless-labiodental-fricative.wav` | f | Voiceless labiodental fricative | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiceless_labiodental_fricative.ogg |
| `voiced-labiodental-fricative.wav` | v | Voiced labiodental fricative | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiced_labiodental_fricative.ogg |
| `voiceless-dental-fricative.wav` | θ | Voiceless dental fricative | Peter Isotalo (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiceless_dental_fricative.ogg |
| `voiced-dental-fricative.wav` | ð | Voiced dental fricative | Peter Isotalo (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiced_dental_fricative.ogg |
| `voiceless-alveolar-sibilant.wav` | s | Voiceless alveolar sibilant | Peter Isotalo | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiceless_alveolar_sibilant.ogg |
| `voiced-alveolar-sibilant.wav` | z | Voiced alveolar sibilant | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiced_alveolar_sibilant.ogg |
| `voiceless-palato-alveolar-sibilant.wav` | ʃ | Voiceless palato-alveolar sibilant | Peter Isotalo | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiceless_palato-alveolar_sibilant.ogg |
| `voiced-palato-alveolar-sibilant.wav` | ʒ | Voiced palato-alveolar sibilant | Peter Isotalo | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiced_palato-alveolar_sibilant.ogg |
| `voiceless-glottal-fricative.wav` | h | Voiceless glottal fricative | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiceless_glottal_fricative.ogg |
| `bilabial-nasal.wav` | m | Bilabial nasal | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Bilabial_nasal.ogg |
| `alveolar-nasal.wav` | n | Alveolar nasal | Peter Isotalo (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Alveolar_nasal.ogg |
| `velar-nasal.wav` | ŋ | Velar nasal | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Velar_nasal.ogg |
| `alveolar-lateral-approximant.wav` | l | Alveolar lateral approximant | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Alveolar_lateral_approximant.ogg |
| `alveolar-approximant.wav` | r | Alveolar approximant | Erutuon | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Alveolar_approximant.ogg |
| `voiced-labio-velar-approximant.wav` | w | Voiced labio-velar approximant | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Voiced_labio-velar_approximant.ogg |
| `palatal-approximant.wav` | j | Palatal approximant | Karmosin~commonswiki (Wikimedia Commons) | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Palatal_approximant.ogg |
| `close-front-unrounded-vowel.wav` | i, iː | Close front unrounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Close_front_unrounded_vowel.ogg |
| `near-close-near-front-unrounded-vowel.wav` | ɪ | Near-close near-front unrounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Near-close_near-front_unrounded_vowel.ogg |
| `open-mid-front-unrounded-vowel.wav` | e | Open-mid front unrounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Open-mid_front_unrounded_vowel.ogg |
| `near-open-front-unrounded-vowel.wav` | æ | Near-open front unrounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Near-open_front_unrounded_vowel.ogg |
| `open-mid-back-unrounded-vowel.wav` | ʌ | Open-mid back unrounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Open-mid_back_unrounded_vowel.ogg |
| `open-back-unrounded-vowel.wav` | ɑː | Open back unrounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Open_back_unrounded_vowel.ogg |
| `open-back-rounded-vowel.wav` | ɒ | Open back rounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Open_back_rounded_vowel.ogg |
| `open-mid-back-rounded-vowel.wav` | ɔː | Open-mid back rounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Open-mid_back_rounded_vowel.ogg |
| `near-close-near-back-rounded-vowel.wav` | ʊ | Near-close near-back rounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Near-close_near-back_rounded_vowel.ogg |
| `close-back-rounded-vowel.wav` | u, uː | Close back rounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Close_back_rounded_vowel.ogg |
| `open-mid-central-unrounded-vowel.wav` | ɜː, ɝː | Open-mid central unrounded vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Open-mid_central_unrounded_vowel.ogg |
| `mid-central-vowel.wav` | ə, ɚ | Mid-central vowel | No machine-readable author provided. Denelson83 assumed (based on copyright claims). | CC BY-SA 3.0 | https://commons.wikimedia.org/wiki/File:Mid-central_vowel.ogg |

## Historical Open Letter Sounds (reference only)

| Directory | Contents | Author | License | Source |
| --- | --- | --- | --- | --- |
| `ols/` | p, b, t, d, k, g, f, v, s, z, h, m, n, l, r, w, j, dʒ | Purple Computer, voice `marin` | CC0 1.0 | https://github.com/purplecomputerorg/openlettersounds |

The files were resampled from 24,000 Hz to 22,050 Hz; the original trimming and loudness
normalization were kept. See `ols/LICENSE`.

## Azure carrier-word slices (AI-generated, primary)

| Directory | Contents | Voice | Source |
| --- | --- | --- | --- |
| `words/us/` | stops, affricates, vowels, diphthongs, rhotics | en-US-AriaNeural | Carrier words listed in `words/us/sources.json` |
| `words/uk/` | stops, affricates, vowels, diphthongs, rhotics | en-GB-SoniaNeural | Carrier words listed in `words/uk/sources.json` |

## Azure fixed phonemes (AI-generated, primary)

| Directory | Contents | Voice | Usage |
| --- | --- | --- | --- |
| `fixed/us/` | f, v, s, z, h, m, n, l, r, w, j, θ, ð, ʃ, ʒ, ŋ | en-US-AriaNeural | Stored WAV, no runtime TTS |
| `fixed/uk/` | f, v, s, z, h, m, n, l, r, w, j, θ, ð, ʃ, ʒ, ŋ | en-GB-SoniaNeural | Stored WAV, no runtime TTS |

Older fixed vowel files remain in these directories for reference; the primary vowel,
diphthong and rhotic mapping now uses `words/<accent>/`.

These files are synthesized with Azure AI Speech and are disclosed as AI-generated voice.
They are not recordings of a human speaker. Generated on the paid Azure Speech tier; see the
Azure Product Terms for output-use rights. Each file is trimmed, faded and peak-normalized.

## Historical human diphthong recordings (reference only)

| File | IPA | Speaker | License | Source |
| --- | --- | --- | --- | --- |
| `diphthong-eɪ.wav` | eɪ | Vealhurl | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Vealhurl-ay.wav |
| `diphthong-aɪ.wav` | aɪ | SpringProof | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-SpringProof-eye.wav |
| `diphthong-aʊ.wav` | aʊ | Pvanp7 | CC0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Pvanp7-aʊ_(diphthong).wav |
| `diphthong-oʊ.wav` | oʊ | Grendelkhan | CC0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-oh.wav |
| `diphthong-əʊ.wav` | əʊ (British) | Vealhurl | CC BY 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Vealhurl-oh_so.wav |
| `diphthong-ɔɪ.wav` | ɔɪ | Vealhurl | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Vealhurl-oy.wav |

## Historical release-only plosive recordings

These files are retained for reference but are no longer used by the primary mapping; the
Open Letter Sounds stop clips replace them.

| File | IPA | Source word | Speaker | License | Source |
| --- | --- | --- | --- | --- | --- |
| `plosive-p.wav` | p | pot | Grendelkhan | CC0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-pot.wav |
| `plosive-b.wav` | b | bat | Grendelkhan | CC0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-bat.wav |
| `plosive-t.wav` | t | top | Grendelkhan | CC0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-top.wav |
| `plosive-d.wav` | d | dog | Grendelkhan | CC0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-dog.wav |
| `plosive-k.wav` | k | cat | Grendelkhan | CC0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-cat.wav |
| `plosive-g.wav` | g, ɡ | goat | Grendelkhan | CC0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-goat.wav |

"""Diary ownership, translation, IPA, versioning, and quota tests."""

import base64
import hashlib
import hmac
import io
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
import wave

import httpx
from PIL import Image
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Family, User
from services.assessment import (
    AssessmentError,
    MockAssessor,
    TencentSOEAssessor,
    get_assessor,
)
from services.audio import (
    AudioValidationError,
    RangeNotSatisfiable,
    parse_byte_range,
    validate_recording_wav,
)
from services.ocr import (
    MOCK_OCR_TEXT,
    MockOCRProvider,
    OCRError,
    TencentOCRProvider,
    get_ocr_provider,
    prepare_ocr_image,
    validate_ocr_image,
)
from services.phonics import (
    _HUMAN_BY_ACCENT,
    _HUMAN_COMPOSITE,
    _human_file,
    generate_phoneme_audio,
    generate_single_phoneme_audio,
    phonemes_for_ipa,
    phonics_for_word,
    syllable_audio_text,
)
from services.syllable_audio import (
    SyllableAudioError,
    build_sequence,
    slice_word_audio,
)
from services.pronunciation import (
    accent_label,
    display_ipa,
    from_dj,
    from_kk,
    to_dj,
    to_kk,
    analyze_sentence,
    clean_manual_ipa,
    ipa_for_word,
    phonetic_syllables_for_word,
    syllable_hint,
    written_syllables,
)
from services.text import (
    chinese_paragraph_indices,
    split_chinese_sentences,
    split_english_sentences,
)
from services.translation import (
    DeepSeekTranslator,
    MockTranslator,
    TranslationError,
    TranslationPair,
    get_translator,
)
from services.tts import (
    CosyVoiceTTSProvider,
    MockTTSProvider,
    TTSError,
    TTSResult,
    VolcengineTTSProvider,
    get_tts_provider,
    tts_cache_key,
    word_tts_context,
    word_tts_ssml,
)

from .audio_prewarm import prewarm_version_audio
from .models import (
    AudioAsset,
    DiaryEntry,
    DiaryReadAloud,
    EnglishVersion,
    PronunciationAttempt,
    Recording,
    Sentence,
    TtsRender,
    UsageCounter,
    WordLookup,
    WordToken,
    WordTtsRender,
)
from .services import (
    TranslationQuotaExceeded,
    WordLookupQuotaExceeded,
    create_aligned_english_version,
    create_english_version,
    lookup_word,
)

MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"
PASSWORD = "Brisk-Cobalt-Orbit-42"
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


def make_user(family, *, phone, display_name, role=User.Role.MEMBER):
    return User.objects.create_user(
        phone=phone,
        password=PASSWORD,
        display_name=display_name,
        family=family,
        role=role,
    )


def make_diary(owner, *, chinese_text="今天天气很好。", title="测试日记"):
    return DiaryEntry.objects.create(
        owner=owner,
        entry_date=timezone.localdate(),
        title=title,
        chinese_text=chinese_text,
    )


class PronunciationServiceTests(TestCase):
    def test_known_words_have_american_ipa_and_stress(self):
        self.assertEqual(ipa_for_word("water"), "ˈwɔtər")
        self.assertEqual(ipa_for_word("thought"), "θɔt")
        self.assertEqual(ipa_for_word("comfortable"), "ˈkʌmfərtəbəl")
        self.assertEqual(ipa_for_word("don't"), "doʊnt")

    def test_unknown_word_is_not_guessed(self):
        self.assertIsNone(ipa_for_word("shazhengzhong"))

    def test_kk_and_dj_transcription_conversion(self):
        self.assertEqual(to_kk("ˈwɔtər"), "'wɔtɚ")
        self.assertEqual(to_kk("neɪmd"), "nemd")
        self.assertEqual(to_kk("ˈɛvri"), "'ɛvri")
        self.assertEqual(to_dj("ˈwɔːtə"), "ˈwɔːtə")
        self.assertEqual(to_dj("ˈfæməli"), "ˈfæməli")
        self.assertEqual(from_kk("'wɔtɚ"), "ˈwɔtər")
        self.assertEqual(from_kk("'kɝli"), "ˈkɜrli")
        self.assertEqual(from_dj("ˈwɔːtə"), "ˈwɔːtə")

    def test_british_ipa_uses_britfone_and_learner_symbols(self):
        self.assertEqual(ipa_for_word("water", "uk"), "ˈwɔːtə")
        self.assertEqual(ipa_for_word("comfortable", "uk"), "ˈkʌmfətəbəl")
        self.assertEqual(ipa_for_word("thought", "uk"), "θɔːt")
        self.assertEqual(ipa_for_word("don't", "uk"), "dəʊnt")
        self.assertEqual(ipa_for_word("named"), "neɪmd")
        self.assertEqual(ipa_for_word("named", "uk"), "neɪmd")
        self.assertEqual(ipa_for_word("family", "uk"), "ˈfæməli")
        self.assertEqual(ipa_for_word("tabby", "uk"), "ˈtæbi")
        self.assertEqual(ipa_for_word("every", "us"), "ˈɛvri")
        self.assertEqual(
            [item.ipa for item in phonetic_syllables_for_word("every", "us")],
            ["ˈɛv", "ri"],
        )
        self.assertIsNone(ipa_for_word("shazhengzhong", "uk"))
        self.assertEqual(accent_label("uk"), "英式")
        self.assertEqual(accent_label("us"), "美式")

    def test_monosyllables_omit_stress_marks(self):
        self.assertEqual(display_ipa("ˈneɪmd"), "neɪmd")
        self.assertEqual(display_ipa("ˈdəʊnt"), "dəʊnt")
        self.assertEqual(display_ipa("ˈwɔtər"), "ˈwɔtər")
        self.assertEqual(display_ipa("bəˈnænə"), "bəˈnænə")

    def test_phonics_breakdown_for_water(self):
        us = phonics_for_word("water", "us")
        self.assertEqual(us.syllables, ("wa", "ter"))
        tabby = phonics_for_word("tabby", "us")
        self.assertEqual(tabby.syllables, ("ta", "bby"))
        family = phonics_for_word("family", "us")
        self.assertEqual(family.syllables, ("fa", "mi", "ly"))
        self.assertEqual(us.ipa, "ˈwɔtər")
        self.assertEqual(us.phonemes, ("w", "ɔ", "t", "ər"))
        self.assertEqual(syllable_audio_text(us), "wa. ter. water.")

        uk = phonics_for_word("water", "uk")
        self.assertEqual(uk.syllables, ("wa", "ter"))
        self.assertEqual(uk.ipa, "ˈwɔːtə")
        self.assertEqual(uk.phonemes, ("w", "ɔː", "t", "ə"))

    def test_phonics_breakdown_for_longer_word(self):
        data = phonics_for_word("comfortable", "us")
        self.assertIn("com", data.syllables)
        self.assertIn("ər", data.phonemes)
        self.assertEqual(phonemes_for_ipa("ˈθɔt"), ("θ", "ɔ", "t"))
        self.assertEqual(phonemes_for_ipa(""), ())

    def test_human_phoneme_audio_uses_recorded_library(self):
        wav, voice, duration_ms = generate_phoneme_audio(
            phonics_for_word("water", "uk")
        )
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertEqual(voice, "fixed-word-ipa")
        self.assertGreater(duration_ms, 0)
        self.assertGreater(len(wav), 1000)

    def test_diphthongs_use_one_complete_word_recording(self):
        for phoneme in ("eɪ", "aɪ", "aʊ", "oʊ"):
            self.assertNotIn(phoneme, _HUMAN_COMPOSITE)
            self.assertIn("words/us/", _HUMAN_BY_ACCENT["us"][phoneme])
            wav, voice, duration_ms = generate_single_phoneme_audio(phoneme)
            self.assertTrue(wav.startswith(b"RIFF"))
            self.assertEqual(voice, "fixed-word-ipa")
            self.assertGreater(duration_ms, 250)

    def test_fixed_library_uses_one_azure_voice(self):
        for table in _HUMAN_BY_ACCENT.values():
            for filename in table.values():
                self.assertTrue(
                    filename.startswith("fixed/")
                    or filename.startswith("words/"),
                    filename,
                )
        self.assertEqual(_human_file("f", "us"), "fixed/us/f.wav")
        self.assertEqual(_human_file("æ", "us"), "fixed/us/ae.wav")
        self.assertEqual(_human_file("æ", "uk"), "fixed/uk/ae.wav")
        self.assertIn("words/us/", _human_file("eɪ", "us") or "")
        self.assertIn("words/uk/", _human_file("eɪ", "uk") or "")
        us = generate_single_phoneme_audio("i", "us")[0]
        uk = generate_single_phoneme_audio("i", "uk")[0]
        self.assertNotEqual(us, uk)

    def test_stops_are_clipped_without_a_vowel(self):
        for phoneme in ("p", "b", "t", "d", "k", "g"):
            _wav, _voice, duration_ms = generate_single_phoneme_audio(
                phoneme
            )
            self.assertGreater(duration_ms, 20)
            self.assertLessEqual(duration_ms, 350)

    def test_analyze_sentence_marks_unknown_and_preserves_order(self):
        tokens = analyze_sentence("I wrote water for Shazhengzhong.")
        self.assertEqual(
            [token.surface for token in tokens],
            ["I", "wrote", "water", "for", "Shazhengzhong"],
        )
        self.assertTrue(tokens[0].ipa)
        self.assertEqual(tokens[-1].source, "unknown")
        self.assertEqual(tokens[-1].ipa, "")

    def test_syllable_hint_splits_written_words(self):
        self.assertIn("·", syllable_hint("comfortable"))
        self.assertIn("·", syllable_hint("water"))
        self.assertEqual(syllable_hint("and"), "")
        self.assertEqual(syllable_hint("the"), "")

    def test_manual_ipa_cleaning(self):
        self.assertEqual(clean_manual_ipa(" /ˈwɔtər/ "), "ˈwɔtər")
        self.assertEqual(clean_manual_ipa(""), "")
        with self.assertRaises(ValueError):
            clean_manual_ipa("<script>")
        with self.assertRaises(ValueError):
            clean_manual_ipa("x" * 121)


class TextServiceTests(TestCase):
    def test_moby_written_syllables_match_learner_expectations(self):
        self.assertEqual(written_syllables("banana"), ("ba", "na", "na"))
        self.assertEqual(written_syllables("tabby"), ("tab", "by"))
        self.assertEqual(
            written_syllables("vegetable"),
            ("veg", "e", "ta", "ble"),
        )

    def test_phonetic_syllables_use_maximal_onset_and_stress(self):
        banana = phonetic_syllables_for_word("banana")
        self.assertEqual([item.ipa for item in banana], ["bə", "ˈnæ", "nə"])
        tabby = phonetic_syllables_for_word("tabby")
        self.assertEqual([item.ipa for item in tabby], ["ˈtæ", "bi"])
        named = phonetic_syllables_for_word("named")
        self.assertEqual([item.ipa for item in named], ["neɪmd"])

    def test_split_lines_and_fallback_punctuation(self):
        self.assertEqual(
            split_english_sentences("One sentence. Two sentences?\nThird!"),
            ["One sentence.", "Two sentences?", "Third!"],
        )

    def test_strips_simple_bullets_and_ignores_blank_lines(self):
        self.assertEqual(
            split_english_sentences("- Hello there.\n\n* How are you?"),
            ["Hello there.", "How are you?"],
        )

    def test_empty_text(self):
        self.assertEqual(split_english_sentences(" \n "), [])

    def test_chinese_paragraph_indices_follow_blank_line_paragraphs(self):
        self.assertEqual(
            chinese_paragraph_indices("第一句。第二句。\n第三句。"),
            [0, 0, 0],
        )
        self.assertEqual(
            chinese_paragraph_indices("第一句。\n\n第二句。"),
            [0, 1],
        )
        self.assertEqual(
            chinese_paragraph_indices("第一句。\n第二句。\n\n第三句。"),
            [0, 0, 1],
        )
        self.assertEqual(
            chinese_paragraph_indices("第一句。第二句。"),
            [0, 0],
        )

    def test_split_chinese_sentences_keeps_punctuation_and_ellipsis(self):
        text = "今天天气很好。我和家人去公园散步。\n晚上看电视！他说……后来呢？"
        self.assertEqual(
            split_chinese_sentences(text),
            [
                "今天天气很好。",
                "我和家人去公园散步。",
                "晚上看电视！",
                "他说……",
                "后来呢？",
            ],
        )

    def test_split_chinese_sentences_does_not_split_decimal_points(self):
        self.assertEqual(
            split_chinese_sentences("版本 1.5 很好。第二句。"),
            ["版本 1.5 很好。", "第二句。"],
        )
        self.assertEqual(split_chinese_sentences(" \n "), [])


class TranslationServiceTests(TestCase):
    def test_mock_translator_does_not_use_network(self):
        result = MockTranslator().translate("今天很好。")
        self.assertIn("Today I wrote", result)

    def test_deepseek_request_shape_and_response(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["authorization"] = request.headers.get("Authorization")
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": "Hello there.\nHow are you?"
                            }
                        }
                    ]
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        translator = DeepSeekTranslator(
            api_key="test-key",
            base_url="https://api.example.invalid",
            model="deepseek-chat",
            client=client,
        )
        result = translator.translate("你好。")

        self.assertEqual(result, "Hello there.\nHow are you?")
        self.assertEqual(
            captured["url"], "https://api.example.invalid/chat/completions"
        )
        self.assertEqual(captured["authorization"], "Bearer test-key")
        self.assertEqual(captured["payload"]["model"], "deepseek-chat")
        self.assertEqual(captured["payload"]["messages"][0]["role"], "system")
        self.assertEqual(captured["payload"]["messages"][1]["content"], "你好。")

    def test_deepseek_http_error_is_generic(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, request=request)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        translator = DeepSeekTranslator(
            api_key="test-key",
            base_url="https://api.example.invalid",
            model="deepseek-chat",
            client=client,
        )
        with self.assertRaises(TranslationError):
            translator.translate("你好。")

    @override_settings(TRANSLATION_PROVIDER="deepseek", DEEPSEEK_API_KEY="")
    def test_missing_key_is_rejected_without_network(self):
        with self.assertRaises(TranslationError):
            get_translator()

    def test_mock_translator_returns_pairs_offline(self):
        pairs = MockTranslator().translate_pairs("今天很好。")
        self.assertEqual(len(pairs), 3)
        self.assertTrue(all(pair.chinese and pair.english for pair in pairs))

    def test_mock_translator_returns_word_translation(self):
        result = MockTranslator().translate_word("water")
        self.assertIn("water", result.translation)
        self.assertEqual(len(result.senses), 1)
        self.assertIn("water", result.senses[0].meaning)

    def test_deepseek_word_request_shape_and_response(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "translation": "水；水域",
                                        "part_of_speech": "n.",
                                    }
                                )
                            }
                        }
                    ]
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        translator = DeepSeekTranslator(
            api_key="test-key",
            base_url="https://api.example.invalid",
            model="deepseek-chat",
            client=client,
        )
        result = translator.translate_word("water")

        self.assertEqual(result.translation, "水；水域")
        self.assertEqual(result.part_of_speech, "n.")
        self.assertEqual(
            captured["payload"]["messages"][1]["content"], "water"
        )
        self.assertIn(
            "English-Chinese dictionary",
            captured["payload"]["messages"][0]["content"],
        )

    def test_deepseek_word_senses_are_structured(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "senses": [
                                            {"pos": "adj.", "meaning": "右边的；正确的"},
                                            {"pos": "n.", "meaning": "权利；右边"},
                                        ]
                                    },
                                    ensure_ascii=False,
                                )
                            }
                        }
                    ]
                },
            )

        translator = DeepSeekTranslator(
            api_key="test-key",
            base_url="https://api.example.invalid",
            model="deepseek-chat",
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        result = translator.translate_word("right")
        self.assertEqual(
            [(sense.pos, sense.meaning) for sense in result.senses],
            [("adj.", "右边的；正确的"), ("n.", "权利；右边")],
        )
        self.assertEqual(result.part_of_speech, "adj.")
        self.assertIn("adj. 右边的；正确的", result.translation)
        self.assertIn("n. 权利；右边", result.translation)

    def test_deepseek_pair_request_shape_and_response(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "translations": [
                                            "Hello there.",
                                            "How are you?",
                                        ]
                                    }
                                )
                            }
                        }
                    ]
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        translator = DeepSeekTranslator(
            api_key="test-key",
            base_url="https://api.example.invalid",
            model="deepseek-chat",
            client=client,
        )
        pairs = translator.translate_pairs("你好。你好吗？")

        self.assertEqual([pair.chinese for pair in pairs], ["你好。", "你好吗？"])
        self.assertEqual(
            [pair.english for pair in pairs],
            ["Hello there.", "How are you?"],
        )
        self.assertIn(
            "translations", captured["payload"]["messages"][0]["content"]
        )
        self.assertEqual(
            json.loads(captured["payload"]["messages"][1]["content"]),
            ["你好。", "你好吗？"],
        )

    def test_deepseek_pair_count_mismatch_raises(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {"translations": ["Only one."]}
                                )
                            }
                        }
                    ]
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        translator = DeepSeekTranslator(
            api_key="test-key",
            base_url="https://api.example.invalid",
            model="deepseek-chat",
            client=client,
        )
        with self.assertRaises(TranslationError):
            translator.translate_pairs("你好。你好吗？")


class DiaryFixtureMixin:
    def setUp(self):
        self.family = Family.objects.create(name="测试家庭")
        self.owner = make_user(
            self.family,
            phone="+8613800000000",
            display_name="管理员",
            role=User.Role.OWNER,
        )
        self.member = make_user(
            self.family,
            phone="+8613900000000",
            display_name="成员",
        )
        self.client.force_login(self.owner, backend=MODEL_BACKEND)


class DiaryPageTests(DiaryFixtureMixin, TestCase):
    def test_list_requires_login_and_only_shows_own_diaries(self):
        own = make_diary(self.owner, title="我的日记")
        other = make_diary(self.member, title="成员日记")
        response = self.client.get(reverse("diary_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, own.title)
        self.assertNotContains(response, other.title)

        self.client.logout()
        response = self.client.get(reverse("diary_list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_owner_cannot_access_member_detail(self):
        other = make_diary(self.member)
        response = self.client.get(reverse("diary_detail", args=[other.id]))
        self.assertEqual(response.status_code, 404)

    def test_create_diary_is_owner_scoped(self):
        response = self.client.post(
            reverse("diary_create"),
            {
                "entry_date": timezone.localdate().isoformat(),
                "title": "今天",
                "chinese_text": "今天我去公园散步。",
            },
        )
        self.assertEqual(response.status_code, 302)
        diary = DiaryEntry.objects.get(title="今天")
        self.assertEqual(diary.owner, self.owner)

    def test_edit_chinese_diary(self):
        diary = make_diary(self.owner, title="旧标题")
        response = self.client.post(
            reverse("diary_edit", args=[diary.id]),
            {
                "entry_date": diary.entry_date.isoformat(),
                "title": "新标题",
                "chinese_text": "修改后的中文。",
            },
        )
        self.assertEqual(response.status_code, 302)
        diary.refresh_from_db()
        self.assertEqual(diary.title, "新标题")
        self.assertEqual(diary.chinese_text, "修改后的中文。")

    def test_delete_diary_requires_confirmation_and_cascades(self):
        diary = make_diary(self.owner)
        version = EnglishVersion.objects.create(
            diary=diary,
            version_no=1,
            english_text="Hello.",
            source=EnglishVersion.Source.MANUAL,
            source_chinese_hash="hash",
        )
        sentence = Sentence.objects.create(version=version, ordinal=0, text="Hello.")
        WordToken.objects.create(
            sentence=sentence,
            ordinal=0,
            surface="Hello",
            ipa="həˈloʊ",
            source=WordToken.Source.MANUAL,
        )

        self.assertEqual(
            self.client.get(reverse("diary_delete", args=[diary.id])).status_code,
            200,
        )
        response = self.client.post(reverse("diary_delete", args=[diary.id]))
        self.assertRedirects(response, reverse("diary_list"))
        self.assertFalse(DiaryEntry.objects.filter(pk=diary.pk).exists())
        self.assertEqual(Sentence.objects.count(), 0)
        self.assertEqual(WordToken.objects.count(), 0)

    def test_translation_requires_post(self):
        diary = make_diary(self.owner)
        response = self.client.get(reverse("diary_translate", args=[diary.id]))
        self.assertEqual(response.status_code, 405)

    def test_cross_user_mutations_return_404(self):
        other = make_diary(self.member)
        version = EnglishVersion.objects.create(
            diary=other,
            version_no=1,
            english_text="Hello.",
            source=EnglishVersion.Source.MANUAL,
            source_chinese_hash="hash",
        )
        sentence = Sentence.objects.create(version=version, ordinal=0, text="Hello.")
        token = WordToken.objects.create(
            sentence=sentence,
            ordinal=0,
            surface="Hello",
            ipa="həˈloʊ",
            source=WordToken.Source.DICTIONARY,
        )
        checks = [
            ("get", reverse("diary_detail", args=[other.id])),
            ("get", reverse("diary_edit", args=[other.id])),
            ("get", reverse("diary_edit_english", args=[other.id])),
            ("post", reverse("diary_translate", args=[other.id])),
            ("get", reverse("diary_delete", args=[other.id])),
            ("post", reverse("diary_delete", args=[other.id])),
            ("get", reverse("edit_sentence_ipa", args=[sentence.id])),
            (
                "post",
                reverse("edit_sentence_ipa", args=[sentence.id]),
                {f"ipa_{token.pk.hex}": "test"},
            ),
        ]
        for method, url, *payload in checks:
            with self.subTest(url=url, method=method):
                response = getattr(self.client, method)(
                    url, *(payload or [{}])
                )
                self.assertEqual(response.status_code, 404)
        self.assertTrue(DiaryEntry.objects.filter(pk=other.pk).exists())


class TranslationFlowTests(DiaryFixtureMixin, TestCase):
    def test_detail_offers_retranslate_after_chinese_edit(self):
        diary = make_diary(self.owner)
        create_english_version(diary, "Hello.", source="manual")
        diary.chinese_text = "修改后的中文内容"
        diary.save(update_fields=["chinese_text"])
        response = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(response, "diary-translate-button")
        self.assertContains(response, "重新翻译")
        self.assertContains(response, "中文日记在生成这版英文后又修改过")

    def test_new_diary_detail_offers_translation_button(self):
        diary = make_diary(self.owner)
        response = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(response, "diary-translate-button")
        self.assertContains(response, "生成英文翻译")
        self.assertContains(response, reverse("diary_translate", args=[diary.id]))

    def test_mock_translation_creates_version_sentences_and_ipa(self):
        diary = make_diary(self.owner)
        response = self.client.post(reverse("diary_translate", args=[diary.id]))
        self.assertRedirects(response, reverse("diary_detail", args=[diary.id]))

        version = diary.current_version
        self.assertIsNotNone(version)
        self.assertEqual(version.source, EnglishVersion.Source.MOCK)
        self.assertEqual(version.version_no, 1)
        self.assertGreaterEqual(version.sentences.count(), 3)
        self.assertTrue(WordToken.objects.filter(sentence__version=version).exists())
        self.assertEqual(
            UsageCounter.objects.get(user=self.owner, feature="translation").request_count,
            1,
        )

        detail = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(detail, "模拟翻译模式")
        self.assertContains(detail, "data-word-card-url")
        self.assertNotContains(detail, "word-ipa")

    def test_mock_translation_creates_chinese_alignment(self):
        diary = make_diary(self.owner)
        self.client.post(reverse("diary_translate", args=[diary.id]))

        version = diary.current_version
        sentences = list(version.sentences.order_by("ordinal"))
        self.assertTrue(all(sentence.chinese_text for sentence in sentences))
        self.assertEqual(
            [sentence.chinese_ordinal for sentence in sentences],
            [0, 1, 2],
        )

        detail = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(detail, "全英文")
        self.assertContains(detail, "中英对照")
        self.assertContains(detail, "Today")
        self.assertContains(detail, "Chinese.")
        self.assertContains(detail, "practice-translation")
        self.assertContains(detail, "今天我写了一篇中文日记。")
        self.assertContains(detail, "data-full-english")
        self.assertContains(detail, "data-read-aloud")
        self.assertContains(detail, "data-word-card-url")
        self.assertContains(detail, "data-word-sheet")
        self.assertContains(detail, "data-diary-read-control")
        self.assertContains(detail, "data-record-control")
        self.assertContains(detail, f'id="sentence-{sentences[0].id}"')
        self.assertContains(detail, "正常朗读这一句")
        self.assertContains(detail, "慢速朗读这一句")
        self.assertNotContains(detail, 'data-view-mode=')
        self.assertNotContains(detail, "data-practice-modal")
        self.assertNotContains(detail, "bilingual-group-link")

    def test_full_english_uses_blank_line_paragraphs(self):
        diary = make_diary(
            self.owner,
            chinese_text="第一句。第二句。\n\n第三句。",
        )
        create_aligned_english_version(
            diary,
            [
                TranslationPair("第一句。", "One."),
                TranslationPair("第二句。", "Two."),
                TranslationPair("第三句。", "Three."),
            ],
            source="manual",
        )
        response = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(
            response,
            'class="full-english-line karaoke-line"',
            count=2,
        )
        self.assertContains(response, 'data-reading-mode="zh"')
        self.assertContains(response, 'data-reading-mode="en"')

    def test_aligned_version_stores_grouped_sentences(self):
        diary = make_diary(self.owner)
        pairs = [
            TranslationPair("今天很好。", "It was a nice day. I went out."),
            TranslationPair("明天见。", "See you tomorrow."),
        ]
        version = create_aligned_english_version(
            diary,
            pairs,
            source="deepseek",
            provider_model="deepseek-chat",
        )

        sentences = list(version.sentences.order_by("ordinal"))
        self.assertEqual(
            [sentence.text for sentence in sentences],
            ["It was a nice day.", "I went out.", "See you tomorrow."],
        )
        self.assertEqual(
            [sentence.chinese_text for sentence in sentences],
            ["今天很好。", "今天很好。", "明天见。"],
        )
        self.assertEqual(
            [sentence.chinese_ordinal for sentence in sentences],
            [0, 0, 1],
        )

    def test_manual_english_version_shows_alignment_notice(self):
        diary = make_diary(self.owner)
        self.client.post(
            reverse("diary_edit_english", args=[diary.id]),
            {"english_text": "Hello world."},
        )
        detail = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(detail, "没有中英文句子对照")

    def test_retranslate_creates_new_version_and_preserves_old(self):
        diary = make_diary(self.owner)
        self.client.post(reverse("diary_translate", args=[diary.id]))
        self.client.post(reverse("diary_translate", args=[diary.id]))
        versions = list(diary.english_versions.order_by("version_no"))
        self.assertEqual([v.version_no for v in versions], [1, 2])
        self.assertEqual(diary.current_version.version_no, 2)

    @override_settings(TRANSLATION_DAILY_REQUEST_LIMIT=1)
    def test_translation_daily_quota_blocks_second_call(self):
        diary = make_diary(self.owner)
        self.client.post(reverse("diary_translate", args=[diary.id]))
        response = self.client.post(
            reverse("diary_translate", args=[diary.id]),
            follow=True,
        )
        self.assertContains(response, "今天最多翻译 1 次")
        self.assertEqual(diary.english_versions.count(), 1)

    def test_manual_english_marks_unknown_tokens(self):
        diary = make_diary(self.owner)
        response = self.client.post(
            reverse("diary_edit_english", args=[diary.id]),
            {"english_text": "Shazhengzhong reads water."},
        )
        self.assertRedirects(response, reverse("diary_detail", args=[diary.id]))
        version = diary.current_version
        self.assertEqual(version.source, EnglishVersion.Source.MANUAL)
        unknown = WordToken.objects.get(surface="Shazhengzhong")
        self.assertEqual(unknown.source, WordToken.Source.UNKNOWN)
        self.assertEqual(unknown.ipa, "")

    def test_editing_chinese_marks_english_as_stale(self):
        diary = make_diary(self.owner)
        self.client.post(reverse("diary_translate", args=[diary.id]))
        self.client.post(
            reverse("diary_edit", args=[diary.id]),
            {
                "entry_date": diary.entry_date.isoformat(),
                "title": diary.title or "",
                "chinese_text": "中文后来改了。",
            },
        )
        response = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(response, "中文日记在生成这版英文后又修改过")

    def test_ipa_correction_updates_only_owned_current_text(self):
        diary = make_diary(self.owner)
        self.client.post(
            reverse("diary_edit_english", args=[diary.id]),
            {"english_text": "I read water."},
        )
        sentence = diary.current_version.sentences.first()
        tokens = list(sentence.tokens.all())
        target = next(token for token in tokens if token.surface.lower() == "water")
        data = {f"ipa_{token.pk.hex}": token.ipa for token in tokens}
        data[f"ipa_{target.pk.hex}"] = "ˈwɔtər"

        response = self.client.post(
            reverse("edit_sentence_ipa", args=[sentence.id]),
            data,
        )
        self.assertRedirects(response, reverse("diary_detail", args=[diary.id]))
        target.refresh_from_db()
        self.assertEqual(target.source, WordToken.Source.MANUAL)
        self.assertEqual(target.ipa, "ˈwɔtər")

    def test_invalid_ipa_is_rejected(self):
        diary = make_diary(self.owner)
        self.client.post(
            reverse("diary_edit_english", args=[diary.id]),
            {"english_text": "I read water."},
        )
        sentence = diary.current_version.sentences.first()
        tokens = list(sentence.tokens.all())
        target = next(token for token in tokens if token.surface.lower() == "water")
        original = target.ipa
        data = {f"ipa_{token.pk.hex}": token.ipa for token in tokens}
        data[f"ipa_{target.pk.hex}"] = "<bad>"
        response = self.client.post(
            reverse("edit_sentence_ipa", args=[sentence.id]),
            data,
        )
        self.assertEqual(response.status_code, 200)
        target.refresh_from_db()
        self.assertEqual(target.ipa, original)


class AudioUtilityTests(TestCase):
    @staticmethod
    def make_wav(duration_ms=500, rate=16000, channels=1, sample_width=2):
        frame_count = int(rate * duration_ms / 1000)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(channels)
            wav.setsampwidth(sample_width)
            wav.setframerate(rate)
            wav.writeframes(b"\x00\x00" * frame_count * channels * (sample_width // 2))
        return buffer.getvalue()

    def test_valid_wav(self):
        self.assertEqual(validate_recording_wav(self.make_wav(500)), 500)

    def test_rejects_wrong_channels_rate_and_too_long(self):
        cases = [
            self.make_wav(channels=2),
            self.make_wav(rate=8000),
            self.make_wav(duration_ms=61_000),
        ]
        for data in cases:
            with self.subTest(), self.assertRaises(AudioValidationError):
                validate_recording_wav(data)

    def test_rejects_non_wav(self):
        with self.assertRaises(AudioValidationError):
            validate_recording_wav(b"not a wav file")

    def test_byte_ranges(self):
        self.assertEqual(parse_byte_range("bytes=0-99", 1000), (0, 99))
        self.assertEqual(parse_byte_range("bytes=900-", 1000), (900, 999))
        self.assertEqual(parse_byte_range("bytes=-50", 1000), (950, 999))
        self.assertEqual(parse_byte_range("bytes=999-2000", 1000), (999, 999))
        for value in ("bytes=1000-", "bytes=20-10", "bytes=abc", "bytes=-0"):
            with self.subTest(value=value), self.assertRaises(RangeNotSatisfiable):
                parse_byte_range(value, 1000)


class AudioTestBase(DiaryFixtureMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.media_dir = tempfile.TemporaryDirectory()
        self.media_override = override_settings(PRIVATE_MEDIA_ROOT=self.media_dir.name)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(self.media_dir.cleanup)

    def make_sentence(self, owner=None, text="I read water slowly."):
        owner = owner or self.owner
        diary = make_diary(owner)
        version = create_english_version(diary, text, source="manual")
        return diary, version.sentences.first()

    @staticmethod
    def wav_bytes(duration_ms=500):
        rate = 16000
        frame_count = int(rate * duration_ms / 1000)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(b"\x00\x00" * frame_count)
        return buffer.getvalue()


class RecordingAndAudioTests(AudioTestBase):
    def test_upload_recording_creates_private_asset(self):
        diary, sentence = self.make_sentence()
        wav_data = self.wav_bytes()
        upload = SimpleUploadedFile("voice.wav", wav_data, content_type="audio/wav")
        response = self.client.post(
            reverse("upload_recording", args=[sentence.id]),
            {"audio": upload},
        )
        self.assertEqual(response.status_code, 201)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertIn("/diaries/audio/", payload["audio_url"])
        self.assertEqual(payload["recording_count"], 1)
        self.assertTrue(payload["created_at_label"])
        self.assertEqual(
            payload["delete_url"],
            reverse("delete_recording", args=[payload["recording_id"]]),
        )

        asset = AudioAsset.objects.get(owner=self.owner, purpose=AudioAsset.Purpose.RECORDING)
        recording = Recording.objects.get(owner=self.owner, sentence=sentence)
        self.assertEqual(recording.audio, asset)
        self.assertEqual(recording.duration_ms, 500)
        stored_path = Path(self.media_dir.name) / asset.relative_path
        self.assertTrue(stored_path.exists())
        self.assertEqual(stored_path.read_bytes(), wav_data)

    def test_invalid_recording_is_rejected(self):
        _, sentence = self.make_sentence()
        upload = SimpleUploadedFile("voice.wav", b"not a wav", content_type="audio/wav")
        response = self.client.post(
            reverse("upload_recording", args=[sentence.id]),
            {"audio": upload},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Recording.objects.exists())
        self.assertFalse(AudioAsset.objects.exists())

    def _upload_recording(self, sentence):
        upload = SimpleUploadedFile(
            "voice.wav",
            self.wav_bytes(),
            content_type="audio/wav",
        )
        response = self.client.post(
            reverse("upload_recording", args=[sentence.id]),
            {"audio": upload},
        )
        self.assertEqual(response.status_code, 201)
        return response

    def test_delete_recording_removes_audio_and_file(self):
        _, sentence = self.make_sentence()
        self._upload_recording(sentence)
        recording = Recording.objects.get(owner=self.owner, sentence=sentence)
        asset = recording.audio
        path = Path(self.media_dir.name) / asset.relative_path
        self.assertTrue(path.exists())

        response = self.client.post(
            reverse("delete_recording", args=[recording.id])
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["remaining"], 0)
        self.assertFalse(Recording.objects.filter(id=recording.id).exists())
        self.assertFalse(AudioAsset.objects.filter(id=asset.id).exists())
        self.assertFalse(path.exists())

    def test_delete_recording_reports_remaining_count(self):
        _, sentence = self.make_sentence()
        self._upload_recording(sentence)
        self._upload_recording(sentence)
        recordings = list(
            Recording.objects.filter(owner=self.owner, sentence=sentence)
        )
        self.assertEqual(len(recordings), 2)
        deleted = recordings[0]
        kept = recordings[1]

        response = self.client.post(
            reverse("delete_recording", args=[deleted.id])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["remaining"], 1)
        self.assertFalse(Recording.objects.filter(id=deleted.id).exists())
        self.assertTrue(Recording.objects.filter(id=kept.id).exists())
        self.assertTrue(
            (Path(self.media_dir.name) / kept.audio.relative_path).exists()
        )

    def test_delete_recording_is_owner_scoped(self):
        _, member_sentence = self.make_sentence(self.member)
        self.client.force_login(self.member, backend=MODEL_BACKEND)
        self._upload_recording(member_sentence)
        recording = Recording.objects.get(
            owner=self.member, sentence=member_sentence
        )

        self.client.force_login(self.owner, backend=MODEL_BACKEND)
        response = self.client.post(
            reverse("delete_recording", args=[recording.id])
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Recording.objects.filter(id=recording.id).exists())

    def test_delete_recording_is_post_only(self):
        _, sentence = self.make_sentence()
        self._upload_recording(sentence)
        recording = Recording.objects.get(owner=self.owner, sentence=sentence)
        response = self.client.get(
            reverse("delete_recording", args=[recording.id])
        )
        self.assertEqual(response.status_code, 405)

    def test_detail_shows_recording_delete_button(self):
        diary, sentence = self.make_sentence()
        self._upload_recording(sentence)
        recording = Recording.objects.get(owner=self.owner, sentence=sentence)
        response = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-recording-history")
        self.assertContains(response, "data-delete-recording")
        self.assertContains(
            response,
            reverse("delete_recording", args=[recording.id]),
        )

    def test_cross_user_upload_is_404(self):
        _, member_sentence = self.make_sentence(self.member)
        upload = SimpleUploadedFile("voice.wav", self.wav_bytes(), content_type="audio/wav")
        response = self.client.post(
            reverse("upload_recording", args=[member_sentence.id]),
            {"audio": upload},
        )
        self.assertEqual(response.status_code, 404)

    def test_audio_requires_login_and_ownership(self):
        _, sentence = self.make_sentence()
        upload = SimpleUploadedFile("voice.wav", self.wav_bytes(), content_type="audio/wav")
        self.client.post(reverse("upload_recording", args=[sentence.id]), {"audio": upload})
        asset = AudioAsset.objects.get(owner=self.owner)
        url = reverse("serve_audio_asset", args=[asset.id])

        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.member, backend=MODEL_BACKEND)
        self.assertEqual(self.client.get(url).status_code, 404)

        self.client.force_login(self.owner, backend=MODEL_BACKEND)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "audio/wav")
        self.assertEqual(response["Accept-Ranges"], "bytes")
        self.assertIn("no-store", response["Cache-Control"])

    def test_audio_range_and_head_requests(self):
        _, sentence = self.make_sentence()
        wav_data = self.wav_bytes()
        upload = SimpleUploadedFile("voice.wav", wav_data, content_type="audio/wav")
        self.client.post(reverse("upload_recording", args=[sentence.id]), {"audio": upload})
        asset = AudioAsset.objects.get(owner=self.owner)
        url = reverse("serve_audio_asset", args=[asset.id])

        ranged = self.client.get(url, HTTP_RANGE="bytes=0-99")
        self.assertEqual(ranged.status_code, 206)
        self.assertEqual(ranged.content, wav_data[:100])
        self.assertEqual(ranged["Content-Range"], f"bytes 0-99/{len(wav_data)}")

        suffix = self.client.get(url, HTTP_RANGE="bytes=-64")
        self.assertEqual(suffix.status_code, 206)
        self.assertEqual(suffix.content, wav_data[-64:])

        head = self.client.head(url)
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.content, b"")
        self.assertEqual(head["Content-Length"], str(len(wav_data)))

        invalid = self.client.get(url, HTTP_RANGE=f"bytes={len(wav_data)}-")
        self.assertEqual(invalid.status_code, 416)

    def test_deleting_diary_removes_audio_file(self):
        diary, sentence = self.make_sentence()
        upload = SimpleUploadedFile("voice.wav", self.wav_bytes(), content_type="audio/wav")
        self.client.post(reverse("upload_recording", args=[sentence.id]), {"audio": upload})
        asset = AudioAsset.objects.get(owner=self.owner)
        path = Path(self.media_dir.name) / asset.relative_path
        self.assertTrue(path.exists())

        response = self.client.post(reverse("diary_delete", args=[diary.id]))
        self.assertRedirects(response, reverse("diary_list"))
        self.assertFalse(path.exists())
        self.assertFalse(AudioAsset.objects.exists())


class TTSFlowTests(AudioTestBase):
    def test_mock_tts_generates_private_audio_and_cache(self):
        diary, sentence = self.make_sentence()
        url = reverse("sentence_tts", args=[sentence.id, "normal"])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)

        render = TtsRender.objects.get(owner=self.owner, sentence=sentence)
        self.assertEqual(render.speed, TtsRender.Speed.NORMAL)
        self.assertEqual(render.provider, "mock")
        self.assertEqual(render.char_count, len(sentence.text))
        path = Path(self.media_dir.name) / render.audio.relative_path
        self.assertTrue(path.exists())
        self.assertEqual(render.audio.content_type, "audio/wav")
        counter = UsageCounter.objects.get(user=self.owner, feature="tts")
        self.assertEqual(counter.request_count, 1)

        # A second click uses the cache and does not consume quota again.
        self.client.post(url)
        self.assertEqual(TtsRender.objects.count(), 1)
        counter.refresh_from_db()
        self.assertEqual(counter.request_count, 1)

        detail = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(detail, "模拟提示音")
        self.assertContains(detail, "我的录音")

    def test_sentence_tts_json_returns_audio_and_timings(self):
        diary, sentence = self.make_sentence()
        url = reverse("sentence_tts", args=[sentence.id, "normal"])
        response = self.client.post(
            url,
            {"format": "json"},
            HTTP_X_REQUESTED_WITH="fetch",
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["cached"])
        self.assertIn("/diaries/audio/", payload["audio_url"])
        self.assertEqual(len(payload["timings"]), len(sentence.text.split()))
        render = TtsRender.objects.get(owner=self.owner, sentence=sentence)
        self.assertEqual(len(render.timings), len(sentence.text.split()))

        cached = self.client.post(
            url,
            {"format": "json"},
            HTTP_X_REQUESTED_WITH="fetch",
        )
        cached_payload = cached.json()
        self.assertTrue(cached_payload["cached"])
        self.assertEqual(cached_payload["audio_url"], payload["audio_url"])
        self.assertEqual(cached_payload["timings"], payload["timings"])
        self.assertEqual(TtsRender.objects.count(), 1)

    def test_normal_and_slow_have_separate_cache_entries(self):
        _, sentence = self.make_sentence()
        self.client.post(reverse("sentence_tts", args=[sentence.id, "normal"]))
        self.client.post(reverse("sentence_tts", args=[sentence.id, "slow"]))
        renders = TtsRender.objects.filter(owner=self.owner, sentence=sentence)
        self.assertEqual(renders.count(), 2)
        self.assertEqual(
            set(renders.values_list("speed", flat=True)),
            {TtsRender.Speed.NORMAL, TtsRender.Speed.SLOW},
        )

    @override_settings(TTS_DAILY_CHAR_LIMIT=1)
    def test_tts_quota_blocks_generation(self):
        _, sentence = self.make_sentence()
        response = self.client.post(
            reverse("sentence_tts", args=[sentence.id, "normal"]),
            follow=True,
        )
        self.assertContains(response, "字符额度")
        self.assertFalse(TtsRender.objects.exists())

    @override_settings(TTS_PROVIDER="volcengine")
    def test_real_tts_requires_voice_and_credentials(self):
        _, sentence = self.make_sentence()
        response = self.client.post(
            reverse("sentence_tts", args=[sentence.id, "normal"]),
            follow=True,
        )
        self.assertContains(response, "尚未配置音色")
        self.assertFalse(TtsRender.objects.exists())

    def test_cross_user_and_anonymous_cannot_access_tts_audio(self):
        _, sentence = self.make_sentence()
        self.client.post(reverse("sentence_tts", args=[sentence.id, "normal"]))
        render = TtsRender.objects.get(owner=self.owner)
        url = reverse("serve_audio_asset", args=[render.audio_id])

        self.client.force_login(self.member, backend=MODEL_BACKEND)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_tts_endpoints_require_post_and_correct_speed(self):
        _, sentence = self.make_sentence()
        self.assertEqual(
            self.client.get(reverse("sentence_tts", args=[sentence.id, "normal"])).status_code,
            405,
        )
        self.assertEqual(
            self.client.post(reverse("sentence_tts", args=[sentence.id, "fast"])).status_code,
            404,
        )

    def test_tts_upload_endpoint_rejects_other_users_sentence(self):
        _, member_sentence = self.make_sentence(self.member)
        response = self.client.post(
            reverse("sentence_tts", args=[member_sentence.id, "normal"])
        )
        self.assertEqual(response.status_code, 404)

    def test_deleting_diary_removes_tts_audio_file(self):
        diary, sentence = self.make_sentence()
        self.client.post(reverse("sentence_tts", args=[sentence.id, "normal"]))
        render = TtsRender.objects.get(owner=self.owner)
        path = Path(self.media_dir.name) / render.audio.relative_path
        self.assertTrue(path.exists())
        self.client.post(reverse("diary_delete", args=[diary.id]))
        self.assertFalse(path.exists())
        self.assertFalse(TtsRender.objects.exists())


class AudioPrewarmTests(AudioTestBase):
    def test_prewarm_generates_sentence_audio(self):
        _diary, sentence = self.make_sentence(text="I read water.")
        missing = prewarm_version_audio(
            self.owner.id,
            sentence.version_id,
            "us",
        )
        self.assertEqual(missing, 0)
        self.assertTrue(
            TtsRender.objects.filter(
                owner=self.owner,
                sentence=sentence,
            ).exists()
        )


class WordTTSFlowTests(AudioTestBase):
    def _token(self):
        _, sentence = self.make_sentence()
        return sentence.tokens.get(surface="water")

    def test_word_tts_context_word_creates_render(self):
        diary, sentence = self.make_sentence(text="I'm happy. They are here.")
        token = sentence.tokens.get(surface="I'm")
        response = self.client.post(reverse("word_tts", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["cached"])
        self.assertTrue(WordTtsRender.objects.filter(target_word="I'm").exists())

    def test_word_line_is_clickable_without_inline_ipa(self):
        diary, sentence = self.make_sentence()
        response = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(response, "data-word-card-url")
        self.assertContains(response, "data-word-sheet")
        self.assertNotContains(response, "word-ipa")
        self.assertNotContains(response, "ˈwɔtər")
        self.assertNotContains(response, "wa·ter")

    def test_word_line_keeps_punctuation_with_words(self):
        diary, _ = self.make_sentence(text="Good morning! I'm Miss Wu.")
        response = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(response, ">Good</button>")
        self.assertContains(response, ">morning!</button>")
        self.assertContains(response, ">Wu.</button>")
        self.assertContains(response, ">I&#x27;m</button>")

    def test_word_tts_generates_private_audio_and_cache(self):
        token = self._token()
        url = reverse("word_tts", args=[token.id])

        first = self.client.post(url)
        self.assertEqual(first.status_code, 200)
        payload = first.json()
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["cached"])
        self.assertIn("/diaries/audio/", payload["audio_url"])

        render = WordTtsRender.objects.get(owner=self.owner)
        self.assertEqual(render.target_word, "water")
        self.assertEqual(render.provider, "mock")
        self.assertEqual(render.audio.purpose, AudioAsset.Purpose.WORD_TTS)
        path = Path(self.media_dir.name) / render.audio.relative_path
        self.assertTrue(path.exists())

        audio = self.client.get(payload["audio_url"])
        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio["Content-Type"], "audio/wav")

        counter = UsageCounter.objects.get(user=self.owner, feature="tts")
        self.assertEqual(counter.request_count, 1)
        self.assertEqual(counter.char_count, len("water"))

        second = self.client.post(url)
        self.assertEqual(second.status_code, 200)
        second_payload = second.json()
        self.assertTrue(second_payload["cached"])
        self.assertEqual(second_payload["audio_url"], payload["audio_url"])
        self.assertEqual(WordTtsRender.objects.count(), 1)
        counter.refresh_from_db()
        self.assertEqual(counter.request_count, 1)

    @override_settings(WORD_TTS_PROVIDER="edge")
    @patch("diaries.views.EdgeTTSProvider")
    def test_word_tts_prefers_edge_tts(self, edge_provider_class):
        edge_provider = edge_provider_class.return_value
        edge_provider.provider = "edge_tts"
        edge_provider.model = "edge-tts"
        edge_provider.voice = "en-US-AriaNeural"
        edge_provider.speech_rate.return_value = 100
        edge_provider.synthesize.return_value = TTSResult(
            data=b"fake-edge-mp3",
            content_type="audio/mpeg",
            extension="mp3",
            duration_ms=0,
            provider="edge_tts",
            model="edge-tts",
            voice="en-US-AriaNeural",
            style="natural",
        )

        token = self._token()
        response = self.client.post(reverse("word_tts", args=[token.id]))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["cached"])
        render = WordTtsRender.objects.get(owner=self.owner)
        self.assertEqual(render.provider, "edge_tts")
        self.assertEqual(render.audio.content_type, "audio/mpeg")
        edge_provider.synthesize.assert_called_once()

    @override_settings(WORD_TTS_PROVIDER="edge")
    @patch("diaries.views.get_tts_provider")
    @patch("diaries.views.EdgeTTSProvider")
    def test_word_tts_falls_back_to_regular_provider(
        self, edge_provider_class, get_provider
    ):
        edge_provider = edge_provider_class.return_value
        edge_provider.provider = "edge_tts"
        edge_provider.model = "edge-tts"
        edge_provider.voice = "en-US-AriaNeural"
        edge_provider.speech_rate.return_value = 100
        edge_provider.synthesize.side_effect = TTSError("edge unavailable")
        get_provider.return_value = MockTTSProvider()

        token = self._token()
        response = self.client.post(reverse("word_tts", args=[token.id]))

        self.assertEqual(response.status_code, 200)
        render = WordTtsRender.objects.get(owner=self.owner)
        self.assertEqual(render.provider, "mock")
        self.assertEqual(render.audio.content_type, "audio/wav")
        counter = UsageCounter.objects.get(user=self.owner, feature="tts")
        self.assertEqual(counter.request_count, 1)

    def test_word_tts_cache_is_per_user(self):
        token = self._token()
        self.client.post(reverse("word_tts", args=[token.id]))

        _, member_sentence = self.make_sentence(self.member)
        member_token = member_sentence.tokens.get(surface="water")
        self.client.force_login(self.member, backend=MODEL_BACKEND)
        response = self.client.post(reverse("word_tts", args=[member_token.id]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["cached"])
        self.assertEqual(WordTtsRender.objects.count(), 2)

    def test_cross_user_and_anonymous_cannot_generate_word_tts(self):
        _, sentence = self.make_sentence(self.member)
        token = sentence.tokens.get(surface="water")
        url = reverse("word_tts", args=[token.id])

        response = self.client.post(url)
        self.assertEqual(response.status_code, 404)

        self.client.logout()
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)

    @override_settings(TTS_DAILY_CHAR_LIMIT=0)
    def test_word_tts_quota_blocks_generation(self):
        token = self._token()
        response = self.client.post(reverse("word_tts", args=[token.id]))
        self.assertEqual(response.status_code, 429)
        self.assertIn("字符额度", response.json()["error"])
        self.assertFalse(WordTtsRender.objects.exists())

    def test_word_tts_requires_post(self):
        token = self._token()
        response = self.client.get(reverse("word_tts", args=[token.id]))
        self.assertEqual(response.status_code, 405)

    def test_deleting_diary_removes_word_tts_audio(self):
        diary, sentence = self.make_sentence()
        token = sentence.tokens.get(surface="water")
        self.client.post(reverse("word_tts", args=[token.id]))
        render = WordTtsRender.objects.get(owner=self.owner)
        path = Path(self.media_dir.name) / render.audio.relative_path
        self.assertTrue(path.exists())

        self.client.post(reverse("diary_delete", args=[diary.id]))
        self.assertFalse(path.exists())
        self.assertFalse(WordTtsRender.objects.exists())


class ReadAloudFlowTests(AudioTestBase):
    def _make_aligned_diary(self, text="Hello there. How are you?"):
        diary = make_diary(self.owner)
        version = create_aligned_english_version(
            diary,
            [TranslationPair("你好。", text)],
            source="manual",
        )
        return diary, version

    def test_read_aloud_generates_private_audio_and_timings(self):
        diary, version = self._make_aligned_diary()
        url = reverse("diary_read_aloud", args=[diary.id])
        response = self.client.post(url)

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["cached"])
        self.assertEqual(payload["speed"], "normal")
        self.assertTrue(payload["timings"])
        self.assertIn("/diaries/audio/", payload["audio_url"])

        read = DiaryReadAloud.objects.get(owner=self.owner, version=version)
        self.assertEqual(read.speed, "normal")
        self.assertEqual(read.audio.purpose, AudioAsset.Purpose.DIARY_TTS)
        self.assertTrue(read.timings)
        path = Path(self.media_dir.name) / read.audio.relative_path
        self.assertTrue(path.exists())

        counter = UsageCounter.objects.get(user=self.owner, feature="tts")
        self.assertEqual(counter.request_count, 1)
        self.assertEqual(
            counter.char_count,
            len("Hello there.\nHow are you?"),
        )

        second = self.client.post(url)
        self.assertEqual(second.status_code, 200)
        second_payload = second.json()
        self.assertTrue(second_payload["cached"])
        self.assertEqual(second_payload["audio_url"], payload["audio_url"])
        self.assertEqual(DiaryReadAloud.objects.count(), 1)
        counter.refresh_from_db()
        self.assertEqual(counter.request_count, 1)

    def test_normal_and_slow_are_cached_separately(self):
        diary, _version = self._make_aligned_diary()
        url = reverse("diary_read_aloud", args=[diary.id])

        normal = self.client.post(url, {"speed": "normal"})
        slow = self.client.post(url, {"speed": "slow"})
        self.assertEqual(normal.status_code, 200)
        self.assertEqual(slow.status_code, 200)
        self.assertNotEqual(
            normal.json()["audio_url"], slow.json()["audio_url"]
        )
        self.assertEqual(DiaryReadAloud.objects.count(), 2)
        self.assertEqual(
            set(DiaryReadAloud.objects.values_list("speed", flat=True)),
            {"normal", "slow"},
        )

        again = self.client.post(url, {"speed": "normal"})
        self.assertTrue(again.json()["cached"])
        self.assertEqual(DiaryReadAloud.objects.count(), 2)
        counter = UsageCounter.objects.get(user=self.owner, feature="tts")
        self.assertEqual(counter.request_count, 2)

    def test_accent_is_part_of_read_aloud_cache(self):
        diary, version = self._make_aligned_diary()
        url = reverse("diary_read_aloud", args=[diary.id])

        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])
        uk = self.client.post(url, {"speed": "normal"})
        self.assertEqual(uk.status_code, 200)
        self.assertFalse(uk.json()["cached"])
        self.assertEqual(
            DiaryReadAloud.objects.get(version=version).accent,
            "uk",
        )

        self.owner.accent = User.Accent.US
        self.owner.save(update_fields=["accent"])
        us = self.client.post(url, {"speed": "normal"})
        self.assertEqual(us.status_code, 200)
        self.assertFalse(us.json()["cached"])
        self.assertNotEqual(
            uk.json()["audio_url"],
            us.json()["audio_url"],
        )
        self.assertEqual(DiaryReadAloud.objects.count(), 2)
        self.assertEqual(
            set(DiaryReadAloud.objects.values_list("accent", flat=True)),
            {"us", "uk"},
        )

        again = self.client.post(url, {"speed": "normal"})
        self.assertTrue(again.json()["cached"])
        self.assertEqual(DiaryReadAloud.objects.count(), 2)

    def test_invalid_read_aloud_speed_is_rejected(self):
        diary, _version = self._make_aligned_diary()
        response = self.client.post(
            reverse("diary_read_aloud", args=[diary.id]),
            {"speed": "fast"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(DiaryReadAloud.objects.exists())

    def test_cross_user_and_anonymous_cannot_generate_read_aloud(self):
        other = make_diary(self.member)
        create_aligned_english_version(
            other,
            [TranslationPair("你好。", "Hello there.")],
            source="manual",
        )
        url = reverse("diary_read_aloud", args=[other.id])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 404)

        self.client.logout()
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)

    def test_read_aloud_requires_post(self):
        diary, _version = self._make_aligned_diary()
        response = self.client.get(reverse("diary_read_aloud", args=[diary.id]))
        self.assertEqual(response.status_code, 405)

    def test_deleting_diary_removes_read_aloud_audio(self):
        diary, _version = self._make_aligned_diary()
        self.client.post(reverse("diary_read_aloud", args=[diary.id]))
        read = DiaryReadAloud.objects.get(owner=self.owner)
        path = Path(self.media_dir.name) / read.audio.relative_path
        self.assertTrue(path.exists())

        self.client.post(reverse("diary_delete", args=[diary.id]))
        self.assertFalse(path.exists())
        self.assertFalse(DiaryReadAloud.objects.exists())

    def test_karaoke_spans_and_read_aloud_control_render(self):
        diary, _version = self._make_aligned_diary()
        response = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(response, "data-read-aloud")
        self.assertContains(response, 'data-read-aloud-speed="normal"')
        self.assertContains(response, 'data-read-aloud-speed="slow"')
        self.assertContains(response, "karaoke-word")
        self.assertContains(response, "全文朗读")


class VolcengineTTSServiceTests(TestCase):
    PCM = b"\x00\x01" * 24_000  # one second at 24 kHz, 16-bit mono

    def _sse_body(self, pcm: bytes, *, end: bool = True) -> bytes:
        middle = len(pcm) // 2
        events = [
            {"code": 0, "data": base64.b64encode(pcm[:middle]).decode("ascii")},
            {"code": 0, "data": base64.b64encode(pcm[middle:]).decode("ascii")},
        ]
        if end:
            events.append({"code": 20_000_000, "usage": {"text_words": 12}})
        return (
            "\n\n".join(f"data: {json.dumps(event)}" for event in events) + "\n\n"
        ).encode("utf-8")

    def _provider(self, handler, **overrides):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        options = {
            "api_key": "test-api-key",
            "resource_id": "seed-tts-2.0",
            "voice": "en_female_dacey_uranus_bigtts",
            "client": client,
        }
        options.update(overrides)
        return VolcengineTTSProvider(**options)

    def test_streams_pcm_and_wraps_wav(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["headers"] = dict(request.headers)
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=self._sse_body(self.PCM),
            )

        provider = self._provider(handler)
        result = provider.synthesize(
            "Hello there.", speed="normal", style="natural"
        )

        self.assertEqual(
            captured["url"],
            "https://openspeech.bytedance.com/api/v3/tts/unidirectional/sse",
        )
        self.assertEqual(captured["headers"]["x-api-key"], "test-api-key")
        self.assertEqual(captured["headers"]["x-api-resource-id"], "seed-tts-2.0")
        self.assertIn("x-api-request-id", captured["headers"])
        self.assertEqual(
            captured["headers"]["x-control-require-usage-tokens-return"],
            "text_words",
        )
        self.assertEqual(
            captured["payload"]["req_params"]["speaker"],
            "en_female_dacey_uranus_bigtts",
        )
        self.assertEqual(captured["payload"]["req_params"]["text"], "Hello there.")
        self.assertEqual(
            captured["payload"]["req_params"]["audio_params"]["format"], "pcm"
        )
        self.assertEqual(
            captured["payload"]["req_params"]["audio_params"]["sample_rate"], 24_000
        )
        self.assertEqual(
            captured["payload"]["req_params"]["audio_params"]["speech_rate"], 0
        )
        self.assertNotIn(
            "emotion", captured["payload"]["req_params"]["audio_params"]
        )

        self.assertEqual(result.content_type, "audio/wav")
        self.assertEqual(result.extension, "wav")
        self.assertEqual(result.duration_ms, 1_000)
        self.assertEqual(result.provider, "volcengine")
        self.assertEqual(result.model, "seed-tts-2.0")
        self.assertEqual(result.voice, "en_female_dacey_uranus_bigtts")
        self.assertEqual(result.style, "natural")

        with wave.open(io.BytesIO(result.data), "rb") as wav:
            self.assertEqual(wav.getnchannels(), 1)
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertEqual(wav.getframerate(), 24_000)
            self.assertEqual(wav.readframes(wav.getnframes()), self.PCM)

    def test_normal_speed_uses_configured_rate(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=self._sse_body(self.PCM),
            )

        provider = self._provider(handler, normal_speech_rate=-20)
        provider.synthesize("Hello there.", speed="normal", style="natural")

        audio = captured["payload"]["req_params"]["audio_params"]
        self.assertEqual(audio["speech_rate"], -20)

    def test_mock_tts_can_return_timings(self):
        result = MockTTSProvider().synthesize(
            "Hello there.",
            speed="normal",
            style="natural",
            enable_subtitles=True,
        )
        self.assertEqual(len(result.timings), 2)
        self.assertEqual(result.timings[0]["word"], "Hello")

    def test_subtitle_timings_are_collected(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            events = [
                {
                    "code": 0,
                    "data": base64.b64encode(
                        self.PCM[: len(self.PCM) // 2]
                    ).decode("ascii"),
                },
                {
                    "code": 0,
                    "sentence": {
                        "text": "Hello there.",
                        "words": [
                            {
                                "word": "Hello",
                                "startTime": 0.1,
                                "endTime": 0.4,
                            },
                            {
                                "word": "there.",
                                "startTime": 0.4,
                                "endTime": 0.7,
                            },
                        ],
                    },
                },
                {
                    "code": 0,
                    "data": base64.b64encode(
                        self.PCM[len(self.PCM) // 2 :]
                    ).decode("ascii"),
                },
                {"code": 20_000_000, "usage": {"text_words": 12}},
            ]
            body = (
                "\n\n".join(
                    f"data: {json.dumps(event)}" for event in events
                )
                + "\n\n"
            ).encode("utf-8")
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=body,
            )

        provider = self._provider(handler)
        result = provider.synthesize(
            "Hello there.",
            speed="normal",
            style="natural",
            enable_subtitles=True,
        )

        self.assertEqual(
            result.timings,
            (
                {"word": "Hello", "start_ms": 100, "end_ms": 400},
                {"word": "there.", "start_ms": 400, "end_ms": 700},
            ),
        )
        self.assertTrue(
            captured["payload"]["req_params"]["audio_params"][
                "enable_subtitle"
            ]
        )

    def test_word_tts_context_mapping(self):
        self.assertEqual(word_tts_context("I'm"), "I'm going home now.")
        self.assertEqual(word_tts_context("I’m"), "I'm going home now.")
        self.assertEqual(word_tts_context("they"), "They are my friends.")
        self.assertEqual(word_tts_context("water"), "")

    def test_word_context_is_sent_as_additions(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=self._sse_body(self.PCM),
            )

        provider = self._provider(handler)
        provider.synthesize(
            "I'm",
            speed="word",
            style="natural",
            context_text="I'm going home now.",
        )

        additions = json.loads(captured["payload"]["req_params"]["additions"])
        self.assertEqual(additions["explicit_language"], "en")
        self.assertEqual(additions["context_text"], "I'm going home now.")
        self.assertEqual(additions["context_language"], "en")

    def test_word_cache_key_includes_context(self):
        base = {
            "provider": "volcengine",
            "model": "seed-tts-2.0",
            "voice": "voice",
            "style": "natural",
            "speed": "word",
            "rate": -20,
            "text": "they",
        }
        self.assertNotEqual(
            tts_cache_key(**base),
            tts_cache_key(**base, context="They are my friends."),
        )
        self.assertNotEqual(
            tts_cache_key(**base, context="They are my friends."),
            tts_cache_key(**base, context="They are my friends!"),
        )

    def test_word_speed_uses_word_rate(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=self._sse_body(self.PCM),
            )

        provider = self._provider(handler, word_speech_rate=10)
        provider.synthesize("water", speed="word", style="natural")

        audio = captured["payload"]["req_params"]["audio_params"]
        self.assertEqual(audio["speech_rate"], 10)

    def test_slow_speed_uses_lower_speech_rate(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=self._sse_body(self.PCM),
            )

        provider = self._provider(handler)
        provider.synthesize("Hello there.", speed="slow", style="neutral")

        audio = captured["payload"]["req_params"]["audio_params"]
        self.assertEqual(audio["speech_rate"], -20)
        self.assertNotIn("emotion", audio)

    def test_legacy_app_id_and_token_auth(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["headers"] = dict(request.headers)
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=self._sse_body(self.PCM),
            )

        provider = self._provider(
            handler, api_key="", app_id="test-app", access_token="test-token"
        )
        provider.synthesize("Hello there.", speed="normal", style="natural")

        self.assertEqual(captured["headers"]["x-api-app-id"], "test-app")
        self.assertEqual(captured["headers"]["x-api-access-key"], "test-token")
        self.assertNotIn("x-api-key", captured["headers"])

    def test_voice_and_resource_mismatch_is_rejected_before_network(self):
        with self.assertRaises(TTSError):
            VolcengineTTSProvider(
                api_key="test-api-key",
                resource_id="seed-tts-2.0",
                voice="BV001_streaming",
            )
        with self.assertRaises(TTSError):
            VolcengineTTSProvider(
                api_key="test-api-key",
                resource_id="seed-tts-1.0",
                voice="en_female_dacey_uranus_bigtts",
            )

    def test_sse_error_frame_is_friendly(self):
        def handler(request: httpx.Request) -> httpx.Response:
            body = (
                'data: {"code": 55000000, '
                '"message": "resource id is mismatched with speaker related resource"}\n\n'
            ).encode("utf-8")
            return httpx.Response(
                200, headers={"content-type": "text/event-stream"}, content=body
            )

        provider = self._provider(handler)
        with self.assertRaises(TTSError) as raised:
            provider.synthesize("Hello there.", speed="normal", style="natural")
        self.assertIn("音色与资源版本", str(raised.exception))

    def test_http_auth_error_is_friendly(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"message": "unauthorized"})

        provider = self._provider(handler)
        with self.assertRaises(TTSError) as raised:
            provider.synthesize("Hello there.", speed="normal", style="natural")
        self.assertIn("鉴权失败", str(raised.exception))

    def test_json_error_body_is_friendly(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json={"code": 40000003, "message": "quota exceeded"},
            )

        provider = self._provider(handler)
        with self.assertRaises(TTSError) as raised:
            provider.synthesize("Hello there.", speed="normal", style="natural")
        self.assertIn("额度", str(raised.exception))

    def test_default_provider_is_mock(self):
        self.assertIsInstance(get_tts_provider(), MockTTSProvider)

    @override_settings(
        TTS_PROVIDER="volcengine",
        VOLCENGINE_API_KEY="test-api-key",
        VOLCENGINE_TTS_VOICE="en_female_dacey_uranus_bigtts",
        VOLCENGINE_RESOURCE_ID="seed-tts-2.0",
    )
    def test_get_provider_builds_volcengine_adapter(self):
        provider = get_tts_provider()
        self.assertIsInstance(provider, VolcengineTTSProvider)
        self.assertEqual(provider.model, "seed-tts-2.0")

    @override_settings(
        TTS_PROVIDER="volcengine",
        VOLCENGINE_API_KEY="test-api-key",
        VOLCENGINE_TTS_VOICE="en_female_hayley_uranus_bigtts",
        VOLCENGINE_TTS_VOICE_UK=(
            "en_female_authoritative-british_uranus_bigtts"
        ),
        VOLCENGINE_RESOURCE_ID="seed-tts-2.0",
    )
    def test_get_provider_uses_accent_voice(self):
        self.assertEqual(
            get_tts_provider("us").voice,
            "en_female_hayley_uranus_bigtts",
        )
        self.assertEqual(
            get_tts_provider("uk").voice,
            "en_female_authoritative-british_uranus_bigtts",
        )

    @override_settings(
        TTS_PROVIDER="volcengine",
        VOLCENGINE_API_KEY="test-api-key",
        VOLCENGINE_TTS_VOICE="en_female_hayley_uranus_bigtts",
        VOLCENGINE_TTS_VOICE_UK="",
        VOLCENGINE_RESOURCE_ID="seed-tts-2.0",
    )
    def test_empty_uk_voice_falls_back_to_us_voice(self):
        self.assertEqual(
            get_tts_provider("uk").voice,
            "en_female_hayley_uranus_bigtts",
        )

    @override_settings(
        TTS_PROVIDER="volcengine",
        VOLCENGINE_API_KEY="",
        VOLCENGINE_APP_ID="",
        VOLCENGINE_ACCESS_TOKEN="",
        VOLCENGINE_TTS_VOICE="",
    )
    def test_get_provider_refuses_missing_configuration(self):
        with self.assertRaises(TTSError):
            get_tts_provider()


class AzureTTSServiceTests(TestCase):
    @override_settings(
        TTS_PROVIDER="azure",
        AZURE_SPEECH_KEY="test-key",
        AZURE_SPEECH_REGION="eastasia",
        AZURE_SPEECH_VOICE_US="en-US-AriaNeural",
        AZURE_SPEECH_VOICE_UK="en-GB-SoniaNeural",
    )
    def test_get_provider_builds_azure_adapter_and_accent_voice(self):
        provider = get_tts_provider("us")
        self.assertEqual(provider.provider, "azure")
        self.assertEqual(provider.voice, "en-US-AriaNeural")
        self.assertEqual(get_tts_provider("uk").voice, "en-GB-SoniaNeural")

    @override_settings(
        TTS_PROVIDER="azure",
        AZURE_SPEECH_KEY="",
        AZURE_SPEECH_REGION="eastasia",
    )
    def test_get_provider_refuses_missing_azure_key(self):
        with self.assertRaises(TTSError):
            get_tts_provider()


class CosyVoiceTTSServiceTests(TestCase):
    @staticmethod
    def _wav(duration_ms=500, rate=24_000):
        frame_count = int(rate * duration_ms / 1000)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(b"\x00\x00" * frame_count)
        return buffer.getvalue()

    def _provider(self, handler, **overrides):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        values = {
            "api_key": "test-key",
            "workspace_id": "ws-test",
            "model": "cosyvoice-v3.5-plus",
            "voice": "cosyvoice-test-voice",
            "base_url": "https://bailian.test/api/v1",
            "ws_url": "wss://bailian.test/api-ws/v1/inference",
            "sample_rate": 24_000,
            "timeout": 20,
            "client": client,
        }
        values.update(overrides)
        return CosyVoiceTTSProvider(**values)

    def test_http_word_synthesis_downloads_audio(self):
        captured = {}
        wav_data = self._wav()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                captured["payload"] = json.loads(request.content.decode("utf-8"))
                captured["headers"] = dict(request.headers)
                return httpx.Response(
                    200,
                    json={
                        "output": {
                            "audio": {"url": "https://audio.test/word.wav"}
                        }
                    },
                )
            if request.url.host == "audio.test":
                return httpx.Response(
                    200,
                    headers={"content-type": "audio/wav"},
                    content=wav_data,
                )
            return httpx.Response(404)

        result = self._provider(handler).synthesize(
            "water", speed="word", style="natural"
        )
        self.assertEqual(result.provider, "cosyvoice")
        self.assertEqual(result.data, wav_data)
        self.assertEqual(result.duration_ms, 500)
        self.assertEqual(result.timings, ())
        self.assertEqual(captured["payload"]["input"]["voice"], "cosyvoice-test-voice")
        self.assertEqual(captured["payload"]["input"]["text"], "water")
        self.assertEqual(
            captured["headers"].get("x-dashscope-workspace"),
            "ws-test",
        )

    def test_ssml_word_synthesis_sends_enable_ssml(self):
        captured = {}
        wav_data = self._wav()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                captured["payload"] = json.loads(request.content.decode("utf-8"))
                return httpx.Response(
                    200,
                    json={"output": {"audio": {"url": "https://audio.test/ssml.wav"}}},
                )
            if request.url.host == "audio.test":
                return httpx.Response(
                    200,
                    headers={"content-type": "audio/wav"},
                    content=wav_data,
                )
            return httpx.Response(404)

        result = self._provider(handler).synthesize_ssml(
            '<speak><phoneme alphabet="cmu" ph="R IH1 V ER0 S AY2 D">riverside</phoneme></speak>',
            speed="word",
            style="word_ssml",
        )
        self.assertEqual(result.data, wav_data)
        self.assertTrue(captured["payload"]["input"]["enable_ssml"])
        self.assertIn("R IH1", captured["payload"]["input"]["text"])

    def test_riverside_has_a_word_ssml_override(self):
        self.assertIn("R IH1 V ER0 S AY2 D", word_tts_ssml("riverside"))
        self.assertEqual(word_tts_ssml("water"), "")

    def test_websocket_sentence_synthesis_collects_timings(self):
        wav_data = self._wav()
        socket = None

        class FakeSocket:
            def __init__(self, messages):
                self.messages = list(messages)
                self.sent = []

            def send(self, message):
                self.sent.append(json.loads(message))

            def recv(self):
                return self.messages.pop(0)

            def close(self):
                pass

        def factory(url, header=None, timeout=None):
            nonlocal socket
            socket = FakeSocket(
                [
                    json.dumps(
                        {
                            "header": {
                                "event": "task-started",
                                "task_id": "task",
                            }
                        }
                    ),
                    json.dumps(
                        {
                            "header": {
                                "event": "result-generated",
                                "task_id": "task",
                            },
                            "payload": {
                                "output": {
                                    "sentence": {
                                        "words": [
                                            {
                                                "text": "Hello",
                                                "begin_time": 0,
                                                "end_time": 400,
                                            },
                                            {
                                                "text": " there",
                                                "begin_time": 400,
                                                "end_time": 900,
                                            },
                                            {
                                                "text": "Hello",
                                                "begin_time": 0,
                                                "end_time": 600,
                                            },
                                        ]
                                    }
                                }
                            },
                        }
                    ),
                    wav_data,
                    json.dumps(
                        {
                            "header": {
                                "event": "task-finished",
                                "task_id": "task",
                            }
                        }
                    ),
                ]
            )
            return socket

        result = self._provider(
            lambda request: httpx.Response(500),
            connection_factory=factory,
        ).synthesize(
            "Hello there.",
            speed="normal",
            style="natural",
            enable_subtitles=True,
        )
        self.assertEqual(result.data, wav_data)
        self.assertEqual(result.duration_ms, 500)
        self.assertEqual(
            [item["word"] for item in result.timings],
            ["Hello", "there"],
        )
        self.assertEqual(result.timings[0]["start_ms"], 0)
        self.assertEqual(socket.sent[0]["header"]["action"], "run-task")
        self.assertTrue(
            socket.sent[0]["payload"]["parameters"]["word_timestamp_enabled"]
        )
        self.assertEqual(socket.sent[1]["header"]["action"], "continue-task")
        self.assertEqual(socket.sent[2]["header"]["action"], "finish-task")

    @override_settings(
        TTS_PROVIDER="cosyvoice",
        DASHSCOPE_API_KEY="test-key",
        DASHSCOPE_WORKSPACE_ID="ws-test",
        COSYVOICE_TTS_MODEL="cosyvoice-v3.5-plus",
        COSYVOICE_TTS_VOICE_US="us-voice",
        COSYVOICE_TTS_VOICE_UK="uk-voice",
        COSYVOICE_TTS_BASE_URL="https://bailian.test/api/v1",
        COSYVOICE_TTS_WS_URL="wss://bailian.test/api-ws/v1/inference",
        COSYVOICE_TTS_SAMPLE_RATE=24_000,
        COSYVOICE_TTS_TIMEOUT=20,
    )
    def test_get_provider_builds_cosyvoice_adapter_and_accent_voice(self):
        provider = get_tts_provider("us")
        self.assertIsInstance(provider, CosyVoiceTTSProvider)
        self.assertEqual(provider.voice, "us-voice")
        self.assertEqual(get_tts_provider("uk").voice, "uk-voice")

    @override_settings(
        TTS_PROVIDER="cosyvoice",
        DASHSCOPE_API_KEY="",
        COSYVOICE_TTS_VOICE_US="us-voice",
    )
    def test_get_provider_refuses_missing_cosyvoice_key(self):
        with self.assertRaises(TTSError):
            get_tts_provider()


class AssessmentServiceTests(TestCase):
    def test_mock_assessor_returns_scores_without_network(self):
        result = MockAssessor().assess("water", b"audio-bytes")
        self.assertEqual(result.provider, "mock")
        self.assertEqual(result.overall_score, 86.0)
        self.assertEqual(result.accuracy, 88.0)
        self.assertEqual(result.fluency, 82.0)
        self.assertEqual(result.completeness, 100.0)
        self.assertTrue(result.detail["mock"])

    def test_default_assessor_is_mock(self):
        self.assertIsInstance(get_assessor(), MockAssessor)

    def test_tencent_signed_url_has_word_mode_and_valid_signature(self):
        assessor = TencentSOEAssessor(
            app_id="125922",
            secret_id="secret-id",
            secret_key="secret-key",
        )
        url = assessor._build_signed_url(
            "hello",
            voice_id="voice-1",
            timestamp=1722321759,
            nonce="42261112",
            expired=1722408159,
        )
        parsed = urlparse(url)
        self.assertEqual(parsed.scheme, "wss")
        self.assertEqual(parsed.netloc, "soe.cloud.tencent.com")
        self.assertEqual(parsed.path, "/soe/api/125922")

        query = parse_qs(parsed.query, keep_blank_values=True)
        signature = query.pop("signature")[0]
        self.assertEqual(query["eval_mode"], ["0"])
        self.assertEqual(query["server_engine_type"], ["16k_en"])
        self.assertEqual(query["voice_format"], ["1"])
        self.assertEqual(query["rec_mode"], ["1"])
        self.assertEqual(query["ref_text"], ["hello"])
        self.assertEqual(query["secretid"], ["secret-id"])
        self.assertEqual(query["voice_id"], ["voice-1"])
        self.assertEqual(query["timestamp"], ["1722321759"])
        self.assertEqual(query["expired"], ["1722408159"])
        self.assertEqual(query["nonce"], ["42261112"])
        self.assertEqual(query["score_coeff"], ["1.0"])
        self.assertEqual(query["text_mode"], ["0"])
        self.assertEqual(query["sentence_info_enabled"], ["0"])
        self.assertEqual(query["keyword"], [""])

        source = "soe.cloud.tencent.com/soe/api/125922?" + "&".join(
            f"{key}={values[0]}" for key, values in sorted(query.items())
        )
        expected = base64.b64encode(
            hmac.new(b"secret-key", source.encode("utf-8"), hashlib.sha1).digest()
        ).decode("ascii")
        self.assertEqual(signature, expected)

    def test_tencent_assessor_sends_audio_and_parses_final_result(self):
        class FakeConnection:
            def __init__(self, messages):
                self.messages = list(messages)
                self.sent = []
                self.closed = False

            def send_binary(self, data):
                self.sent.append(("binary", data))

            def send(self, data):
                self.sent.append(("text", data))

            def recv(self):
                return self.messages.pop(0)

            def close(self):
                self.closed = True

        fake = FakeConnection(
            [
                json.dumps({"code": 0, "final": 0, "result": None}),
                json.dumps(
                    {
                        "code": 0,
                        "final": 1,
                        "result": {
                            "SuggestedScore": 92,
                            "PronAccuracy": 90,
                            "PronFluency": 88,
                            "PronCompletion": 100,
                            "MatchTag": 0,
                            "Phone": [{"Phone": "w"}],
                            "Stress": 1,
                            "DetectedStress": 0,
                        },
                    }
                ),
            ]
        )
        captured = {}

        def factory(url, timeout):
            captured["url"] = url
            captured["timeout"] = timeout
            return fake

        assessor = TencentSOEAssessor(
            app_id="app",
            secret_id="sid",
            secret_key="skey",
            connection_factory=factory,
        )
        result = assessor.assess("water", b"wav-bytes")

        self.assertEqual(result.overall_score, 92.0)
        self.assertEqual(result.accuracy, 90.0)
        self.assertEqual(result.fluency, 88.0)
        self.assertEqual(result.completeness, 100.0)
        self.assertEqual(result.match_tag, 0)
        self.assertEqual(result.detail["phones"], [{"Phone": "w"}])
        self.assertEqual(fake.sent[0], ("binary", b"wav-bytes"))
        self.assertEqual(json.loads(fake.sent[1][1]), {"type": "end"})
        self.assertTrue(fake.closed)
        self.assertIn("eval_mode=0", captured["url"])
        self.assertEqual(captured["timeout"], 20)

    def test_tencent_assessor_maps_resource_package_error(self):
        class FakeConnection:
            def __init__(self):
                self.closed = False

            def send_binary(self, data):
                pass

            def send(self, data):
                pass

            def recv(self):
                return json.dumps(
                    {
                        "code": 4004,
                        "message": "资源包耗尽，请开通后付费或者购买资源包",
                        "final": 0,
                    }
                )

            def close(self):
                self.closed = True

        fake = FakeConnection()
        assessor = TencentSOEAssessor(
            app_id="app",
            secret_id="sid",
            secret_key="skey",
            connection_factory=lambda url, timeout: fake,
        )
        with self.assertRaises(AssessmentError) as raised:
            assessor.assess("water", b"audio")
        self.assertIn("额度不足", str(raised.exception))
        self.assertIn("资源包", str(raised.exception))
        self.assertTrue(fake.closed)

    def test_tencent_assessor_maps_oov_error(self):
        class FakeConnection:
            def __init__(self):
                self.closed = False

            def send_binary(self, data):
                pass

            def send(self, data):
                pass

            def recv(self):
                return json.dumps({"code": 4103, "message": "OOV", "final": 1})

            def close(self):
                self.closed = True

        fake = FakeConnection()
        assessor = TencentSOEAssessor(
            app_id="app",
            secret_id="sid",
            secret_key="skey",
            connection_factory=lambda url, timeout: fake,
        )
        with self.assertRaises(AssessmentError) as raised:
            assessor.assess("shazhengzhong", b"audio")
        self.assertIn("词典", str(raised.exception))
        self.assertTrue(fake.closed)

    @override_settings(
        ASSESSMENT_PROVIDER="tencent",
        TENCENT_SOE_APP_ID="",
        TENCENTCLOUD_SECRET_ID="",
        TENCENTCLOUD_SECRET_KEY="",
    )
    def test_tencent_requires_credentials(self):
        with self.assertRaises(AssessmentError):
            get_assessor()


class AssessmentFlowTests(AudioTestBase):
    def _upload(self, duration_ms=500, filename="word.wav"):
        return SimpleUploadedFile(
            filename,
            self.wav_bytes(duration_ms),
            content_type="audio/wav",
        )

    def test_mock_assessment_creates_private_attempt_and_scores(self):
        diary, sentence = self.make_sentence()
        token = sentence.tokens.first()
        response = self.client.post(
            reverse("assess_word", args=[token.id]),
            {"audio": self._upload()},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["overall_score"], 86.0)
        self.assertEqual(payload["accuracy"], 88.0)

        attempt = PronunciationAttempt.objects.get(owner=self.owner, word_token=token)
        self.assertEqual(attempt.target_word, token.surface)
        self.assertEqual(attempt.provider, "mock")
        self.assertEqual(attempt.audio.purpose, AudioAsset.Purpose.ASSESSMENT)
        path = Path(self.media_dir.name) / attempt.audio.relative_path
        self.assertTrue(path.exists())

        audio = self.client.get(payload["audio_url"])
        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio["Content-Type"], "audio/wav")

        counter = UsageCounter.objects.get(user=self.owner, feature="assessment")
        self.assertEqual(counter.request_count, 1)
        self.assertEqual(counter.char_count, len(token.surface))

    def test_cross_user_and_anonymous_cannot_assess(self):
        _, sentence = self.make_sentence(self.member)
        token = sentence.tokens.first()
        url = reverse("assess_word", args=[token.id])

        response = self.client.post(url, {"audio": self._upload()})
        self.assertEqual(response.status_code, 404)

        self.client.logout()
        response = self.client.post(url, {"audio": self._upload()})
        self.assertEqual(response.status_code, 302)

    def test_rejects_invalid_audio(self):
        _, sentence = self.make_sentence()
        token = sentence.tokens.first()
        upload = SimpleUploadedFile("bad.txt", b"not audio", content_type="text/plain")
        response = self.client.post(
            reverse("assess_word", args=[token.id]),
            {"audio": upload},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(PronunciationAttempt.objects.exists())

    def test_rejects_audio_longer_than_ten_seconds(self):
        _, sentence = self.make_sentence()
        token = sentence.tokens.first()
        response = self.client.post(
            reverse("assess_word", args=[token.id]),
            {"audio": self._upload(duration_ms=11_000)},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("10", response.json()["error"])
        self.assertFalse(PronunciationAttempt.objects.exists())

    @override_settings(ASSESSMENT_DAILY_REQUEST_LIMIT=1)
    def test_assessment_quota_blocks_second_attempt(self):
        _, sentence = self.make_sentence()
        token = sentence.tokens.first()
        url = reverse("assess_word", args=[token.id])

        first = self.client.post(url, {"audio": self._upload()})
        self.assertEqual(first.status_code, 200)

        second = self.client.post(url, {"audio": self._upload()})
        self.assertEqual(second.status_code, 429)
        self.assertIn("最多测评 1 次", second.json()["error"])
        self.assertEqual(PronunciationAttempt.objects.count(), 1)

    def test_assessment_requires_post(self):
        _, sentence = self.make_sentence()
        token = sentence.tokens.first()
        response = self.client.get(reverse("assess_word", args=[token.id]))
        self.assertEqual(response.status_code, 405)

    def test_cross_user_cannot_access_assessment_audio(self):
        _, sentence = self.make_sentence()
        token = sentence.tokens.first()
        response = self.client.post(
            reverse("assess_word", args=[token.id]),
            {"audio": self._upload()},
        )
        attempt = PronunciationAttempt.objects.get(owner=self.owner)
        url = reverse("serve_audio_asset", args=[attempt.audio_id])

        self.client.force_login(self.member, backend=MODEL_BACKEND)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_deleting_diary_removes_assessment_audio(self):
        diary, sentence = self.make_sentence()
        token = sentence.tokens.first()
        self.client.post(
            reverse("assess_word", args=[token.id]),
            {"audio": self._upload()},
        )
        attempt = PronunciationAttempt.objects.get(owner=self.owner)
        path = Path(self.media_dir.name) / attempt.audio.relative_path
        self.assertTrue(path.exists())

        self.client.post(reverse("diary_delete", args=[diary.id]))
        self.assertFalse(path.exists())
        self.assertFalse(PronunciationAttempt.objects.exists())

    def test_assessment_result_is_available_in_word_card(self):
        diary, sentence = self.make_sentence()
        token = sentence.tokens.first()
        self.client.post(
            reverse("assess_word", args=[token.id]),
            {"audio": self._upload()},
        )
        response = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertContains(response, "data-word-sheet")
        self.assertContains(response, "data-assess-button")
        self.assertNotContains(response, "准确度")


class WordLookupServiceTests(DiaryFixtureMixin, TestCase):
    def test_lookup_word_uses_dictionary_and_cache(self):
        lookup = lookup_word(self.owner, "water")
        self.assertEqual(lookup.word, "water")
        self.assertEqual(lookup.display_word, "water")
        self.assertEqual(lookup.ipa, "ˈwɔtər")
        self.assertIn("·", lookup.syllables)
        self.assertIn("模拟释义", lookup.translation)
        self.assertTrue(lookup.senses)

        counter = UsageCounter.objects.get(user=self.owner, feature="word_lookup")
        self.assertEqual(counter.request_count, 1)

        again = lookup_word(self.owner, "Water")
        self.assertEqual(again.pk, lookup.pk)
        counter.refresh_from_db()
        self.assertEqual(counter.request_count, 1)

    def test_lookup_word_rejects_invalid_input(self):
        with self.assertRaises(ValidationError):
            lookup_word(self.owner, "")
        with self.assertRaises(ValidationError):
            lookup_word(self.owner, "hello world")

    @override_settings(WORD_LOOKUP_DAILY_REQUEST_LIMIT=0)
    def test_lookup_word_quota_blocks_new_word(self):
        with self.assertRaises(WordLookupQuotaExceeded):
            lookup_word(self.owner, "water")
        self.assertFalse(WordLookup.objects.exists())


class WordLookupPageTests(DiaryFixtureMixin, TestCase):
    def test_lookup_page_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("word_lookup"))
        self.assertEqual(response.status_code, 302)

    def test_lookup_page_renders_result_and_controls(self):
        response = self.client.post(reverse("word_lookup"), {"q": "water"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "water")
        self.assertContains(response, "&#x27;wɔtɚ")
        self.assertContains(response, "wa·ter")
        self.assertContains(response, "模拟释义")
        self.assertContains(response, "data-word-play")
        self.assertContains(response, "data-assess-button")
        self.assertEqual(WordLookup.objects.count(), 1)

    def test_lookup_page_omits_stress_for_monosyllable(self):
        lookup_word(self.owner, "named")
        lookup = WordLookup.objects.get(word="named")
        lookup.ipa = "ˈneɪmd"
        lookup.ipa_uk = "ˈneɪmd"
        lookup.save(update_fields=["ipa", "ipa_uk"])

        response = self.client.post(reverse("word_lookup"), {"q": "named"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "/nemd/")
        self.assertNotContains(response, "/ˈneɪmd/")

    def test_lookup_page_reuses_cached_word(self):
        first = self.client.post(reverse("word_lookup"), {"q": "water"})
        second = self.client.post(reverse("word_lookup"), {"q": "Water"})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(WordLookup.objects.count(), 1)
        counter = UsageCounter.objects.get(user=self.owner, feature="word_lookup")
        self.assertEqual(counter.request_count, 1)

    def test_lookup_page_shows_error_for_invalid_word(self):
        response = self.client.post(
            reverse("word_lookup"), {"q": "hello world"}
        )
        self.assertContains(response, "单个英文单词")
        self.assertFalse(WordLookup.objects.exists())

    def test_lookup_get_query_reuses_cached_word(self):
        self.client.post(reverse("word_lookup"), {"q": "water"})
        response = self.client.get(reverse("word_lookup") + "?q=water")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "water")
        self.assertEqual(WordLookup.objects.count(), 1)
        counter = UsageCounter.objects.get(
            user=self.owner, feature="word_lookup"
        )
        self.assertEqual(counter.request_count, 1)


class LookupTTSFlowTests(AudioTestBase):
    def _lookup(self):
        return lookup_word(self.owner, "water")

    def test_lookup_tts_generates_private_audio_and_cache(self):
        lookup = self._lookup()
        url = reverse("lookup_tts", args=[lookup.id])

        first = self.client.post(url)
        self.assertEqual(first.status_code, 200)
        payload = first.json()
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["cached"])
        self.assertIn("/diaries/audio/", payload["audio_url"])

        render = WordTtsRender.objects.get(owner=self.owner, lookup=lookup)
        self.assertIsNone(render.sentence)
        self.assertEqual(render.target_word, "water")
        self.assertEqual(render.audio.purpose, AudioAsset.Purpose.WORD_TTS)
        path = Path(self.media_dir.name) / render.audio.relative_path
        self.assertTrue(path.exists())

        second = self.client.post(url)
        self.assertTrue(second.json()["cached"])
        self.assertEqual(WordTtsRender.objects.count(), 1)

    def test_lookup_tts_requires_post(self):
        lookup = self._lookup()
        response = self.client.get(reverse("lookup_tts", args=[lookup.id]))
        self.assertEqual(response.status_code, 405)


class LookupAssessmentFlowTests(AudioTestBase):
    def test_lookup_assessment_creates_attempt(self):
        lookup = lookup_word(self.owner, "water")
        upload = SimpleUploadedFile(
            "word.wav",
            self.wav_bytes(500),
            content_type="audio/wav",
        )
        response = self.client.post(
            reverse("assess_lookup", args=[lookup.id]),
            {"audio": upload},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["overall_score"], 86.0)

        attempt = PronunciationAttempt.objects.get(
            owner=self.owner, lookup=lookup
        )
        self.assertIsNone(attempt.word_token)
        self.assertEqual(attempt.target_word, "water")
        self.assertIsNone(attempt.audio.sentence)
        counter = UsageCounter.objects.get(
            user=self.owner, feature="assessment"
        )
        self.assertEqual(counter.request_count, 1)

    def test_lookup_assessment_requires_login(self):
        lookup = lookup_word(self.owner, "water")
        self.client.logout()
        upload = SimpleUploadedFile(
            "word.wav",
            self.wav_bytes(500),
            content_type="audio/wav",
        )
        response = self.client.post(
            reverse("assess_lookup", args=[lookup.id]),
            {"audio": upload},
        )
        self.assertEqual(response.status_code, 302)

    def test_lookup_assessment_rejects_invalid_audio(self):
        lookup = lookup_word(self.owner, "water")
        upload = SimpleUploadedFile(
            "bad.txt", b"not audio", content_type="text/plain"
        )
        response = self.client.post(
            reverse("assess_lookup", args=[lookup.id]),
            {"audio": upload},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(PronunciationAttempt.objects.exists())


class AccentPreferenceTests(DiaryFixtureMixin, TestCase):
    def test_set_accent_updates_user_and_returns_to_next_page(self):
        response = self.client.post(
            reverse("set_accent"),
            {"accent": "uk", "next": reverse("diary_list")},
        )
        self.assertRedirects(response, reverse("diary_list"))
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.accent, User.Accent.UK)

    def test_invalid_accent_is_rejected(self):
        response = self.client.post(
            reverse("set_accent"),
            {"accent": "ca", "next": reverse("diary_list")},
        )
        self.assertRedirects(response, reverse("home"))
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.accent, User.Accent.US)

    def test_external_next_url_is_not_followed(self):
        response = self.client.post(
            reverse("set_accent"),
            {"accent": "uk", "next": "https://example.invalid/steal"},
        )
        self.assertRedirects(response, reverse("home"))

    def test_nav_shows_both_accent_choices(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "data-accent-menu")
        self.assertContains(response, "accent-option")
        self.assertContains(response, "nav-link")
        self.assertContains(response, 'name="accent"')
        self.assertContains(response, 'value="uk"')
        self.assertContains(response, "美音")
        self.assertContains(response, "英音")


class AccentIPATests(DiaryFixtureMixin, TestCase):
    def _water_diary(self):
        diary = make_diary(self.owner)
        version = create_english_version(
            diary,
            "water",
            source="manual",
        )
        token = version.sentences.get().tokens.get()
        return diary, version, token

    def test_word_card_uses_uk_ipa_for_uk_user(self):
        _diary, _version, token = self._water_diary()
        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])

        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["ipa"], "ˈwɔːtə")

    def test_word_card_keeps_us_ipa_for_us_user(self):
        _diary, _version, token = self._water_diary()
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["ipa"], "'wɔtɚ")

    def test_lookup_page_uses_uk_ipa_for_uk_user(self):
        lookup_word(self.owner, "water")
        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])

        response = self.client.post(
            reverse("word_lookup"),
            {"q": "water"},
        )
        self.assertContains(response, "/ˈwɔːtə/")
        self.assertNotContains(response, "/ˈwɔtər/")

    def test_uk_ipa_correction_writes_ipa_uk_only(self):
        _diary, _version, token = self._water_diary()
        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])

        response = self.client.post(
            reverse("edit_sentence_ipa", args=[token.sentence_id]),
            {f"ipa_{token.pk.hex}": "test-uk"},
        )
        self.assertRedirects(
            response,
            reverse("diary_detail", args=[token.sentence.version.diary_id]),
        )
        token.refresh_from_db()
        self.assertEqual(token.ipa_uk, "test-uk")
        self.assertEqual(token.ipa, "ˈwɔtər")
        self.assertEqual(token.source, WordToken.Source.MANUAL)


class PhonicsPageTests(DiaryFixtureMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.diary = make_diary(self.owner)
        self.version = create_english_version(
            self.diary,
            "water",
            source="manual",
        )
        self.token = self.version.sentences.get().tokens.get()
        self.lookup = lookup_word(self.owner, "water")

    def test_detail_page_does_not_link_to_word_phonics(self):
        response = self.client.get(
            reverse("diary_detail", args=[self.diary.id])
        )
        self.assertNotContains(
            response,
            reverse("word_phonics", args=[self.token.id]),
        )

    def test_word_phonics_page_renders_breakdown_and_controls(self):
        response = self.client.get(
            reverse("word_phonics", args=[self.token.id])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "自然拼读")
        self.assertContains(response, "音节拼读")
        self.assertContains(response, "wa")
        self.assertContains(response, "ter")
        self.assertContains(response, "&#x27;wɔtɚ")
        self.assertContains(response, 'data-phonics-mode="phoneme"')
        self.assertContains(response, 'data-phonics-mode="syllable"')

    def test_word_phonics_page_uses_uk_breakdown_for_uk_user(self):
        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])
        response = self.client.get(
            reverse("word_phonics", args=[self.token.id])
        )
        self.assertContains(response, "ˈwɔːtə")
        self.assertNotContains(response, "ˈwɔtər")

    def test_word_phonics_page_is_owner_scoped(self):
        self.client.force_login(self.member, backend=MODEL_BACKEND)
        response = self.client.get(
            reverse("word_phonics", args=[self.token.id])
        )
        self.assertEqual(response.status_code, 404)

        self.client.logout()
        response = self.client.get(
            reverse("word_phonics", args=[self.token.id])
        )
        self.assertEqual(response.status_code, 302)

    def test_lookup_page_does_not_link_to_phonics(self):
        response = self.client.post(
            reverse("word_lookup"),
            {"q": "water"},
        )
        self.assertNotContains(
            response,
            reverse("lookup_phonics", args=[self.lookup.id]),
        )
        self.assertNotContains(response, "拼读示范")

    def test_lookup_phonics_page_renders(self):
        response = self.client.get(
            reverse("lookup_phonics", args=[self.lookup.id])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "water")
        self.assertContains(response, "自然拼读")

        self.client.logout()
        response = self.client.get(
            reverse("lookup_phonics", args=[self.lookup.id])
        )
        self.assertEqual(response.status_code, 302)


class PhonicsAudioTests(AudioTestBase):
    def _token(self):
        diary = make_diary(self.owner)
        version = create_english_version(
            diary,
            "water",
            source="manual",
        )
        return version.sentences.get().tokens.get()

    def test_syllable_audio_is_private_cached_and_quota_counted(self):
        token = self._token()
        url = reverse(
            "word_phonics_audio",
            args=[token.id, "syllable"],
        )
        first = self.client.post(url)
        self.assertEqual(first.status_code, 200)
        payload = first.json()
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["cached"])

        render = WordTtsRender.objects.get(owner=self.owner)
        self.assertEqual(render.target_word, "water")
        self.assertEqual(render.audio.purpose, AudioAsset.Purpose.WORD_TTS)
        path = Path(self.media_dir.name) / render.audio.relative_path
        self.assertTrue(path.exists())

        second = self.client.post(url)
        self.assertTrue(second.json()["cached"])
        self.assertEqual(WordTtsRender.objects.count(), 1)
        counter = UsageCounter.objects.get(user=self.owner, feature="tts")
        self.assertEqual(counter.request_count, 1)

    def test_phoneme_audio_is_private_and_cached(self):
        token = self._token()
        url = reverse(
            "word_phonics_audio",
            args=[token.id, "phoneme"],
        )
        with patch(
            "diaries.views.generate_phoneme_audio",
            return_value=(self.wav_bytes(200), "espeak-test", 200),
        ):
            first = self.client.post(url)
            self.assertEqual(first.status_code, 200)
            self.assertTrue(first.json()["ok"])
            render = WordTtsRender.objects.get(owner=self.owner)
            self.assertEqual(render.provider, "human_phonemes")
            self.assertEqual(render.voice, "fixed-word-ipa")
            self.assertEqual(
                render.audio.purpose,
                AudioAsset.Purpose.WORD_TTS,
            )
            path = Path(self.media_dir.name) / render.audio.relative_path
            self.assertTrue(path.exists())

            second = self.client.post(url)
            self.assertTrue(second.json()["cached"])
            self.assertEqual(WordTtsRender.objects.count(), 1)

    def test_single_phoneme_audio_prefers_human_recording(self):
        _diary, sentence = self.make_sentence(text="paper")
        token = sentence.tokens.get(surface="paper")
        url = reverse("word_phoneme_audio", args=[token.id, 0])
        with patch("diaries.views._azure_single_phoneme_payload") as azure:
            response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        azure.assert_not_called()
        render = WordTtsRender.objects.get(owner=self.owner)
        self.assertEqual(render.provider, "human_phoneme")
        self.assertLessEqual(render.audio.duration_ms, 350)

    def test_lookup_phonics_audio_uses_lookup_target(self):
        lookup = lookup_word(self.owner, "water")
        url = reverse(
            "lookup_phonics_audio",
            args=[lookup.id, "syllable"],
        )
        response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        render = WordTtsRender.objects.get(owner=self.owner)
        self.assertEqual(render.lookup, lookup)
        self.assertIsNone(render.sentence)

    def test_invalid_phonics_mode_is_rejected(self):
        token = self._token()
        response = self.client.post(
            reverse("word_phonics_audio", args=[token.id, "fast"])
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(WordTtsRender.objects.exists())

    def test_phonics_audio_is_owner_scoped_and_post_only(self):
        token = self._token()
        url = reverse(
            "word_phonics_audio",
            args=[token.id, "syllable"],
        )
        self.assertEqual(self.client.get(url).status_code, 405)

        self.client.force_login(self.member, backend=MODEL_BACKEND)
        self.assertEqual(self.client.post(url).status_code, 404)

        self.client.logout()
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)


class OCRServiceTests(TestCase):
    def test_mock_provider_returns_fixed_text_without_network(self):
        result = MockOCRProvider().recognize(TINY_PNG)
        self.assertEqual(result.text, MOCK_OCR_TEXT)
        self.assertEqual(result.provider, "mock")
        self.assertEqual(result.line_count, 2)

    def test_image_validation_accepts_png_and_rejects_other_bytes(self):
        self.assertEqual(validate_ocr_image(TINY_PNG), "image/png")
        with self.assertRaises(OCRError):
            validate_ocr_image(b"not an image")
        with self.assertRaises(OCRError):
            validate_ocr_image(b"")

    def _png(self, width=100, height=80):
        image = Image.new("RGB", (width, height), (240, 240, 240))
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    def test_prepare_ocr_image_crops_normalized_region(self):
        cropped = prepare_ocr_image(
            self._png(100, 80),
            (0.25, 0.25, 0.5, 0.5),
        )
        result = Image.open(io.BytesIO(cropped))
        self.assertEqual(result.size, (50, 40))
        self.assertEqual(result.format, "JPEG")
        self.assertLessEqual(len(cropped), 5 * 1024 * 1024)

    def test_prepare_ocr_image_compresses_large_photo(self):
        cropped = prepare_ocr_image(self._png(3000, 100), None)
        result = Image.open(io.BytesIO(cropped))
        self.assertEqual(result.format, "JPEG")
        self.assertLessEqual(max(result.size), 2400)

    def test_prepare_ocr_image_reencodes_small_photo(self):
        prepared = prepare_ocr_image(self._png(100, 80), None)
        result = Image.open(io.BytesIO(prepared))
        self.assertEqual(result.format, "JPEG")
        self.assertEqual(result.size, (100, 80))

    def test_prepare_ocr_image_rejects_invalid_crop(self):
        with self.assertRaises(OCRError):
            prepare_ocr_image(self._png(), (0.8, 0.1, 0.5, 0.5))

    def test_prepare_ocr_image_uses_exif_orientation_before_crop(self):
        image = Image.new("RGB", (100, 50), (255, 255, 255))
        exif = image.getexif()
        exif[0x0112] = 6
        output = io.BytesIO()
        image.save(output, format="JPEG", exif=exif)
        prepared = prepare_ocr_image(output.getvalue(), (0, 0, 0.5, 0.5))
        result = Image.open(io.BytesIO(prepared))
        self.assertEqual(result.size, (25, 50))

    def test_tencent_provider_signs_and_parses_detected_text(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["headers"] = request.headers
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                request=request,
                json={
                    "Response": {
                        "TextDetections": [
                            {"DetectedText": "Hello."},
                            {"DetectedText": "How are you?"},
                        ],
                        "RequestId": "test-request",
                    }
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        provider = TencentOCRProvider(
            secret_id="AKIDtest",
            secret_key="test-secret",
            timestamp=1700000000,
            client=client,
        )
        result = provider.recognize(TINY_PNG)

        self.assertEqual(result.text, "Hello.\nHow are you?")
        self.assertEqual(result.provider, "tencent_ocr")
        self.assertEqual(captured["url"], "https://ocr.tencentcloudapi.com/")
        headers = captured["headers"]
        self.assertEqual(headers["X-TC-Action"], "GeneralBasicOCR")
        self.assertEqual(headers["X-TC-Version"], "2018-11-19")
        self.assertEqual(headers["X-TC-Region"], "ap-guangzhou")
        self.assertIn(
            "Credential=AKIDtest/2023-11-14/ocr/tc3_request",
            headers["Authorization"],
        )
        self.assertIn("SignedHeaders=content-type;host", headers["Authorization"])
        self.assertEqual(captured["payload"]["LanguageType"], "zh")
        self.assertEqual(
            base64.b64decode(captured["payload"]["ImageBase64"]),
            TINY_PNG,
        )

    def test_tencent_provider_maps_error_without_leaking_secrets(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                request=request,
                json={
                    "Response": {
                        "Error": {
                            "Code": "AuthFailure.SignatureFailure",
                            "Message": "bad signature",
                        },
                        "RequestId": "test-request",
                    }
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        provider = TencentOCRProvider(
            secret_id="AKIDtest",
            secret_key="test-secret",
            client=client,
        )
        with self.assertRaises(OCRError) as raised:
            provider.recognize(TINY_PNG)
        message = str(raised.exception)
        self.assertIn("AuthFailure.SignatureFailure", message)
        self.assertNotIn("test-secret", message)

    @override_settings(OCR_PROVIDER="mock")
    def test_default_provider_is_mock(self):
        self.assertIsInstance(get_ocr_provider(), MockOCRProvider)

    @override_settings(
        OCR_PROVIDER="tencent",
        TENCENTCLOUD_SECRET_ID="",
        TENCENTCLOUD_SECRET_KEY="",
    )
    def test_tencent_requires_credentials(self):
        with self.assertRaises(OCRError):
            get_ocr_provider()


class EnglishToChineseTranslationTests(TestCase):
    def test_mock_translator_returns_one_chinese_pair_per_sentence(self):
        pairs = MockTranslator().translate_english_pairs(
            "Hello. How are you?"
        )
        self.assertEqual(len(pairs), 2)
        self.assertEqual(
            [pair.english for pair in pairs],
            ["Hello.", "How are you?"],
        )
        self.assertTrue(all("模拟翻译" in pair.chinese for pair in pairs))

    def test_deepseek_english_pair_request_shape_and_response(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["payload"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {"translations": ["你好。", "你好吗？"]}
                                )
                            }
                        }
                    ]
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        translator = DeepSeekTranslator(
            api_key="test-key",
            base_url="https://api.example.invalid",
            model="deepseek-chat",
            client=client,
        )
        pairs = translator.translate_english_pairs("Hello. How are you?")

        self.assertEqual([pair.chinese for pair in pairs], ["你好。", "你好吗？"])
        self.assertEqual(
            [pair.english for pair in pairs],
            ["Hello.", "How are you?"],
        )
        self.assertEqual(captured["payload"]["max_tokens"], 4096)
        self.assertIn(
            "English",
            captured["payload"]["messages"][0]["content"],
        )
        self.assertEqual(
            json.loads(captured["payload"]["messages"][1]["content"]),
            ["Hello.", "How are you?"],
        )

    def test_deepseek_english_pair_count_mismatch_raises(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {"translations": ["只有一句。"]}
                                )
                            }
                        }
                    ]
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        translator = DeepSeekTranslator(
            api_key="test-key",
            base_url="https://api.example.invalid",
            model="deepseek-chat",
            client=client,
        )
        with self.assertRaises(TranslationError):
            translator.translate_english_pairs("Hello. How are you?")


class OCRFlowTests(DiaryFixtureMixin, TestCase):
    def _image(self):
        return SimpleUploadedFile(
            "page.png",
            TINY_PNG,
            content_type="image/png",
        )

    def test_ocr_page_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("ocr_upload"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_ocr_upload_shows_editable_text_without_creating_diary(self):
        response = self.client.post(
            reverse("ocr_upload"),
            {"step": "ocr", "image": self._image()},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "校对识别结果")
        self.assertContains(response, "The weather is lovely today.")
        self.assertFalse(DiaryEntry.objects.exists())
        counter = UsageCounter.objects.get(user=self.owner, feature="ocr")
        self.assertEqual(counter.request_count, 1)

    def test_ocr_upload_rejects_non_image(self):
        upload = SimpleUploadedFile(
            "page.png",
            b"not an image",
            content_type="image/png",
        )
        response = self.client.post(
            reverse("ocr_upload"),
            {"step": "ocr", "image": upload},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "只支持 JPG")
        self.assertFalse(DiaryEntry.objects.exists())
        self.assertFalse(
            UsageCounter.objects.filter(user=self.owner, feature="ocr").exists()
        )

    def test_ocr_upload_accepts_crop_coordinates(self):
        response = self.client.post(
            reverse("ocr_upload"),
            {
                "step": "ocr",
                "image": self._image(),
                "crop_x": "0.1",
                "crop_y": "0.2",
                "crop_w": "0.5",
                "crop_h": "0.4",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "校对识别结果")
        self.assertEqual(
            UsageCounter.objects.get(user=self.owner, feature="ocr").request_count,
            1,
        )

    def test_ocr_upload_rejects_invalid_crop(self):
        response = self.client.post(
            reverse("ocr_upload"),
            {
                "step": "ocr",
                "image": self._image(),
                "crop_x": "0.8",
                "crop_y": "0.1",
                "crop_w": "0.5",
                "crop_h": "0.5",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "裁剪区域无效")
        self.assertFalse(
            UsageCounter.objects.filter(user=self.owner, feature="ocr").exists()
        )

    @override_settings(OCR_DAILY_REQUEST_LIMIT=0)
    def test_ocr_quota_blocks_upload(self):
        response = self.client.post(
            reverse("ocr_upload"),
            {"step": "ocr", "image": self._image()},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "今天最多识别 0 张照片")
        self.assertFalse(DiaryEntry.objects.exists())

    @override_settings(
        OCR_PROVIDER="tencent",
        TENCENTCLOUD_SECRET_ID="",
        TENCENTCLOUD_SECRET_KEY="",
    )
    def test_missing_ocr_credentials_shows_friendly_error(self):
        response = self.client.post(
            reverse("ocr_upload"),
            {"step": "ocr", "image": self._image()},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "尚未配置")
        self.assertFalse(DiaryEntry.objects.exists())

    def test_create_from_ocr_text_creates_owned_aligned_ocr_diary(self):
        response = self.client.post(
            reverse("ocr_upload"),
            {
                "step": "create",
                "title": "书页练习",
                "english_text": (
                    "The weather is lovely today. "
                    "I took a walk with my family."
                ),
            },
        )
        diary = DiaryEntry.objects.get()
        self.assertRedirects(
            response,
            reverse("diary_detail", args=[diary.id]),
        )
        self.assertEqual(diary.owner, self.owner)
        self.assertEqual(diary.title, "书页练习")
        self.assertIn("模拟翻译", diary.chinese_text)
        version = diary.current_version
        self.assertEqual(version.source, EnglishVersion.Source.OCR)
        self.assertEqual(version.version_no, 1)
        self.assertEqual(version.sentences.count(), 2)
        self.assertTrue(
            all(sentence.chinese_text for sentence in version.sentences.all())
        )
        counter = UsageCounter.objects.get(
            user=self.owner, feature="translation"
        )
        self.assertEqual(counter.request_count, 1)
        self.assertFalse(
            UsageCounter.objects.filter(user=self.owner, feature="ocr").exists()
        )

    def test_create_from_chinese_ocr_text_translates_to_english(self):
        response = self.client.post(
            reverse("ocr_upload"),
            {
                "step": "create",
                "direction": "zh_to_en",
                "title": "中文书页",
                "source_text": "今天天气很好。",
            },
        )
        diary = DiaryEntry.objects.get()
        self.assertRedirects(
            response,
            reverse("diary_detail", args=[diary.id]),
        )
        self.assertEqual(diary.title, "中文书页")
        version = diary.current_version
        self.assertEqual(version.source, EnglishVersion.Source.OCR)
        self.assertTrue(version.sentences.exists())
        self.assertTrue(
            all(
                sentence.chinese_text and sentence.text
                for sentence in version.sentences.all()
            )
        )

    def test_chinese_to_english_requires_chinese_text(self):
        response = self.client.post(
            reverse("ocr_upload"),
            {
                "step": "create",
                "direction": "zh_to_en",
                "source_text": "English only",
            },
        )
        self.assertContains(response, "没有找到中文内容")
        self.assertFalse(DiaryEntry.objects.exists())

    def test_ocr_diary_detail_shows_ocr_notice(self):
        self.client.post(
            reverse("ocr_upload"),
            {
                "step": "create",
                "title": "书页练习",
                "english_text": "The weather is lovely today.",
            },
        )
        diary = DiaryEntry.objects.get()
        response = self.client.get(reverse("diary_detail", args=[diary.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "拍照识别生成的练习页")
        self.assertContains(response, "拍照识别")
        self.assertContains(response, "data-word-sheet hidden")
        self.assertContains(response, "data-diary-read-control")

    def test_create_requires_english_text(self):
        response = self.client.post(
            reverse("ocr_upload"),
            {"step": "create", "english_text": "只有中文。"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "没有找到英文内容")
        self.assertFalse(DiaryEntry.objects.exists())

    @override_settings(TRANSLATION_DAILY_REQUEST_LIMIT=0)
    def test_create_translation_quota_keeps_text_and_creates_nothing(self):
        english_text = "The weather is lovely today."
        response = self.client.post(
            reverse("ocr_upload"),
            {"step": "create", "english_text": english_text},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "今天最多翻译 0 次")
        self.assertContains(response, english_text)
        self.assertFalse(DiaryEntry.objects.exists())


class WordCardTests(AudioTestBase):
    def _water_token(self):
        _diary, sentence = self.make_sentence(text="I read water slowly.")
        return sentence.tokens.get(surface="water")

    def test_word_card_returns_senses_ipa_syllables_and_audio_urls(self):
        token = self._water_token()
        response = self.client.post(reverse("word_card", args=[token.id]))

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["word"], "water")
        self.assertEqual(payload["ipa"], "'wɔtɚ")
        self.assertEqual(payload["syllables"], ["wa", "ter"])
        self.assertTrue(payload["senses"])
        self.assertIn("模拟释义", payload["senses"][0]["meaning"])
        self.assertEqual(
            payload["word_tts_url"],
            reverse("word_tts", args=[token.id]),
        )
        self.assertEqual(
            payload["assess_url"],
            reverse("assess_word", args=[token.id]),
        )
        self.assertEqual(
            payload["syllable_audio_urls"],
            [
                reverse("word_syllable_audio", args=[token.id, 0]),
                reverse("word_syllable_audio", args=[token.id, 1]),
            ],
        )
        self.assertTrue(payload["syllable_sequence_url"])
        self.assertEqual(WordLookup.objects.count(), 1)

    def test_word_card_returns_british_syllables_for_family(self):
        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])
        _diary, sentence = self.make_sentence(text="family")
        token = sentence.tokens.get(surface="family")
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["ipa"], "ˈfæməli")
        self.assertEqual(payload["syllables"], ["fa", "mi", "ly"])
        self.assertEqual(
            [item["ipa"] for item in payload["phonetic_syllables"]],
            ["ˈfæ", "mə", "li"],
        )
        self.assertEqual(
            payload["syllable_phonemes"],
            [["f", "æ"], ["m", "ə"], ["l", "i"]],
        )
        self.assertEqual(
            [(item["letter"], item["phoneme"]) for item in payload["letter_cards"]],
            [
                ("f", "f"),
                ("a", "æ"),
                ("m", "m"),
                ("i", "ə"),
                ("l", "l"),
                ("y", "i"),
            ],
        )

    def test_word_card_aligns_spoken_and_written_syllables(self):
        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])
        _diary, sentence = self.make_sentence(text="vegetable")
        token = sentence.tokens.get(surface="vegetable")
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["ipa"], "ˈvedʒtəbəl")
        self.assertEqual(payload["syllables"], ["ve", "ge", "ta", "ble"])
        self.assertEqual(
            [item["ipa"] for item in payload["phonetic_syllables"]],
            ["ˈvedʒ", "tə", "bəl"],
        )
        self.assertEqual(
            payload["syllable_phonemes"],
            [["v", "e", "dʒ"], ["t", "ə"], ["b", "ə", "l"]],
        )
        self.assertEqual(
            "".join(item["letter"] for item in payload["letter_cards"]),
            "vegetable",
        )

    def test_word_card_maps_syllabic_le_to_l_and_silent_e(self):
        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])
        _diary, sentence = self.make_sentence(text="little")
        token = sentence.tokens.get(surface="little")
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        cards = response.json()["letter_cards"]
        self.assertEqual((cards[-2]["letter"], cards[-2]["phoneme"]), ("l", "l"))
        self.assertIsNotNone(cards[-2]["phoneme_index"])
        self.assertEqual((cards[-1]["letter"], cards[-1]["phoneme"]), ("e", ""))
        self.assertIsNone(cards[-1]["phoneme_index"])

    def test_word_card_uses_british_tabby_fallback(self):
        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])
        _diary, sentence = self.make_sentence(text="tabby")
        token = sentence.tokens.get(surface="tabby")
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["ipa"], "ˈtæbi")
        self.assertEqual(
            [item["ipa"] for item in payload["phonetic_syllables"]],
            ["ˈtæ", "bi"],
        )
        self.assertEqual(payload["syllables"], ["ta", "bby"])

        # Older tokens may not have stored UK IPA; the card should use the
        # freshly computed British pronunciation instead of showing nothing.
        token.ipa_uk = ""
        token.save(update_fields=["ipa_uk"])
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.json()["ipa"], "ˈtæbi")

    def test_word_card_groups_digraphs_and_r_controlled_vowels(self):
        cases = {
            "fur": [("f", "f"), ("ur", "ɝ")],
            "curly": [
                ("c", "k"),
                ("ur", "ɝ"),
                ("l", "l"),
                ("y", "i"),
            ],
            "yellow": [
                ("y", "j"),
                ("e", "ɛ"),
                ("ll", "l"),
                ("ow", "o"),
            ],
            "doesn't": [
                ("d", "d"),
                ("o", "ʌ"),
                ("es", "z"),
                ("n", "n"),
                ("'t", "t"),
            ],
            "named": [
                ("n", "n"),
                ("a-e", "e"),
                ("m", "m"),
                ("d", "d"),
            ],
        }
        for word, expected in cases.items():
            _diary, sentence = self.make_sentence(text=word)
            token = sentence.tokens.get()
            response = self.client.post(
                reverse("word_card", args=[token.id])
            )
            self.assertEqual(response.status_code, 200, word)
            cards = response.json()["letter_cards"]
            self.assertEqual(
                [(card["letter"], card["phoneme"]) for card in cards],
                expected,
                word,
            )

    def test_word_card_uses_two_syllable_every(self):
        _diary, sentence = self.make_sentence(text="every")
        token = sentence.tokens.get(surface="every")
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["ipa"], "'ɛvri")
        self.assertEqual(payload["phonemes"], ["ɛ", "v", "r", "i"])
        self.assertEqual(
            [item["ipa"] for item in payload["phonetic_syllables"]],
            ["'ɛv", "ri"],
        )
        self.assertEqual(
            [(card["letter"], card["phoneme"]) for card in payload["letter_cards"]],
            [
                ("e", "ɛ"),
                ("v", "v"),
                ("e", ""),
                ("r", "r"),
                ("y", "i"),
            ],
        )

    def test_word_card_exposes_kk_and_dj_labels(self):
        token = self._water_token()
        payload = self.client.post(
            reverse("word_card", args=[token.id])
        ).json()
        self.assertEqual(payload["transcription"], "KK")
        self.assertEqual(payload["transcription_label"], "KK 美音")

        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])
        payload = self.client.post(
            reverse("word_card", args=[token.id])
        ).json()
        self.assertEqual(payload["transcription"], "DJ")
        self.assertEqual(payload["transcription_label"], "DJ 英音")

    def test_word_card_groups_british_r_controlled_vowels(self):
        self.owner.accent = User.Accent.UK
        self.owner.save(update_fields=["accent"])
        _diary, sentence = self.make_sentence(text="curly")
        token = sentence.tokens.get(surface="curly")
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        cards = response.json()["letter_cards"]
        self.assertEqual(
            [(card["letter"], card["phoneme"]) for card in cards],
            [("c", "k"), ("ur", "ɜː"), ("l", "l"), ("y", "i")],
        )

    def test_word_card_returns_direct_phoneme_file_urls(self):
        token = self._water_token()
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(
            len(payload["phoneme_audio_urls"]),
            len(payload["phonemes"]),
        )
        self.assertEqual(
            len(payload["phoneme_rates"]),
            len(payload["phonemes"]),
        )
        self.assertIn(
            "/phonemes/fixed/us/",
            payload["phoneme_audio_urls"][0],
        )
        self.assertGreater(payload["phoneme_rates"][0], 0.2)
        self.assertLess(payload["phoneme_rates"][0], 0.55)

    def test_phoneme_library_audio_is_private_and_cacheable(self):
        url = reverse(
            "phoneme_library_audio",
            kwargs={"filename": "fixed/us/f.wav"},
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "audio/wav")
        self.assertIn("private", response["Cache-Control"])
        self.assertIn("immutable", response["Cache-Control"])

        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.owner, backend=MODEL_BACKEND)
        missing = reverse(
            "phoneme_library_audio",
            kwargs={"filename": "fixed/us/not-a-file.wav"},
        )
        self.assertEqual(self.client.get(missing).status_code, 404)

    def test_word_card_returns_phonics_cards_for_tabby(self):
        _diary, sentence = self.make_sentence(text="tabby")
        token = sentence.tokens.get(surface="tabby")
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["syllables"], ["ta", "bby"])
        self.assertEqual(payload["phonemes"], ["t", "æ", "b", "i"])
        self.assertTrue(payload["natural_phonics_url"])
        self.assertEqual(len(payload["phoneme_audio_urls"]), 4)

    def test_word_card_omits_stress_for_monosyllable(self):
        _diary, sentence = self.make_sentence(text="I named him.")
        token = sentence.tokens.get(surface="named")
        # Simulate an older stored value created before the display rule.
        token.ipa = "ˈneɪmd"
        token.ipa_uk = "ˈneɪmd"
        token.save(update_fields=["ipa", "ipa_uk"])

        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["ipa"], "nemd")
        self.assertEqual(payload["phonetic_syllables"][0]["ipa"], "nemd")

    def test_word_card_reuses_cached_dictionary_entry(self):
        token = self._water_token()
        first = self.client.post(reverse("word_card", args=[token.id]))
        second = self.client.post(reverse("word_card", args=[token.id]))

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(WordLookup.objects.count(), 1)
        counter = UsageCounter.objects.get(
            user=self.owner, feature="word_lookup"
        )
        self.assertEqual(counter.request_count, 1)

    def test_word_card_enriches_legacy_dictionary_entry(self):
        token = self._water_token()
        old = WordLookup.objects.create(
            word="water",
            display_word="water",
            ipa="ˈwɔtər",
            ipa_uk="ˈwɔːtə",
            syllables="wa·ter",
            translation="水",
            part_of_speech="n.",
            provider="old",
            model="old",
        )
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        old.refresh_from_db()
        self.assertTrue(old.senses)
        self.assertIn("模拟释义", response.json()["senses"][0]["meaning"])

    @override_settings(WORD_LOOKUP_DAILY_REQUEST_LIMIT=0)
    def test_word_card_keeps_audio_available_when_lookup_quota_is_exhausted(self):
        token = self._water_token()
        response = self.client.post(reverse("word_card", args=[token.id]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["senses"], [])
        self.assertTrue(payload["warning"])
        self.assertTrue(payload["tts_ready"])
        self.assertTrue(payload["word_tts_url"])

    def test_word_card_is_owner_scoped_and_post_only(self):
        _diary, member_sentence = self.make_sentence(self.member)
        member_token = member_sentence.tokens.get(surface="water")
        url = reverse("word_card", args=[member_token.id])

        self.assertEqual(self.client.post(url).status_code, 404)
        own_token = self._water_token()
        self.assertEqual(
            self.client.get(reverse("word_card", args=[own_token.id])).status_code,
            405,
        )
        self.client.logout()
        self.assertEqual(
            self.client.post(reverse("word_card", args=[own_token.id])).status_code,
            302,
        )


class SyllableSliceServiceTests(TestCase):
    @staticmethod
    def _silent_wav(duration_ms=1000, rate=24000):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(rate)
            wav_file.writeframes(
                b"\x00\x00" * int(rate * duration_ms / 1000)
            )
        return buffer.getvalue()

    @staticmethod
    def _assessment(*spans, labels=None):
        return SimpleNamespace(
            detail={
                "words": [
                    {
                        "PhoneInfos": [
                            {
                                "Phone": labels[index] if labels else "",
                                "MemBeginTime": start,
                                "MemEndTime": end,
                            }
                            for index, (start, end) in enumerate(spans)
                        ]
                    }
                ]
            }
        )

    def test_banana_is_sliced_into_three_clips_and_sequence_has_full_word(self):
        if shutil.which("ffmpeg") is None:
            self.skipTest("ffmpeg is required for syllable slicing")
        spans = (
            (0, 100),
            (100, 300),
            (300, 350),
            (350, 550),
            (550, 600),
            (600, 900),
        )
        with patch("services.syllable_audio.get_assessor") as assessor_factory:
            assessor_factory.return_value.assess.return_value = self._assessment(
                *spans
            )
            sliced = slice_word_audio(
                "banana",
                "us",
                self._silent_wav(),
            )

        self.assertEqual(
            [clip.ipa for clip in sliced.clips],
            ["bə", "ˈnæ", "nə"],
        )
        self.assertEqual(len(sliced.clips), 3)
        self.assertTrue(all(clip.duration_ms > 0 for clip in sliced.clips))
        sequence, duration_ms = build_sequence(sliced)
        self.assertGreater(duration_ms, sliced.duration_ms)
        self.assertGreater(duration_ms, sum(c.duration_ms for c in sliced.clips))
        with wave.open(io.BytesIO(sequence), "rb") as wav_file:
            self.assertGreater(wav_file.getnframes(), 0)

    def test_phone_count_mismatch_falls_back_instead_of_guessing(self):
        if shutil.which("ffmpeg") is None:
            self.skipTest("ffmpeg is required for syllable slicing")
        with patch("services.syllable_audio.get_assessor") as assessor_factory:
            assessor_factory.return_value.assess.return_value = self._assessment(
                (0, 100),
            )
            with self.assertRaises(SyllableAudioError):
                slice_word_audio("banana", "us", self._silent_wav())

    def test_reduced_phone_count_uses_vowel_nuclei(self):
        if shutil.which("ffmpeg") is None:
            self.skipTest("ffmpeg is required for syllable slicing")
        # SOE returns 8 phones for "actually", while the CMU breakdown has 7.
        spans = (
            (150, 320),
            (320, 380),
            (380, 490),
            (490, 510),
            (510, 530),
            (530, 550),
            (550, 610),
            (610, 850),
        )
        labels = ("ae", "k", "ch", "ah", "w", "ah", "l", "iy")
        with patch("services.syllable_audio.get_assessor") as assessor_factory:
            assessor_factory.return_value.assess.return_value = self._assessment(
                *spans,
                labels=labels,
            )
            sliced = slice_word_audio(
                "actually",
                "us",
                self._silent_wav(),
            )

        self.assertEqual(len(sliced.clips), 4)
        self.assertEqual(
            [clip.ipa for clip in sliced.clips],
            ["ˈæk", "ˌtʃu", "ə", "li"],
        )
        self.assertEqual(
            len({clip.duration_ms for clip in sliced.clips}),
            4,
        )


class SyllableAudioTests(AudioTestBase):
    def _water_token(self):
        _diary, sentence = self.make_sentence(text="I read water slowly.")
        return sentence.tokens.get(surface="water")

    def test_single_syllable_audio_is_private_cached_and_quota_counted(self):
        token = self._water_token()
        url = reverse("word_syllable_audio", args=[token.id, 0])
        first = self.client.post(url)
        self.assertEqual(first.status_code, 200)
        payload = first.json()
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["cached"])

        render = WordTtsRender.objects.get(owner=self.owner)
        self.assertEqual(render.target_word, "water")
        self.assertEqual(render.audio.purpose, AudioAsset.Purpose.WORD_TTS)
        self.assertTrue((Path(self.media_dir.name) / render.audio.relative_path).exists())

        second = self.client.post(url)
        self.assertTrue(second.json()["cached"])
        self.assertEqual(WordTtsRender.objects.count(), 1)
        counter = UsageCounter.objects.get(user=self.owner, feature="tts")
        self.assertEqual(counter.char_count, len("wa"))

    def test_invalid_syllable_index_is_rejected(self):
        token = self._water_token()
        response = self.client.post(
            reverse("word_syllable_audio", args=[token.id, 99])
        )
        self.assertEqual(response.status_code, 400)

    def test_syllable_audio_is_owner_scoped_and_post_only(self):
        _diary, member_sentence = self.make_sentence(self.member)
        member_token = member_sentence.tokens.get(surface="water")
        url = reverse("word_syllable_audio", args=[member_token.id, 0])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 404)

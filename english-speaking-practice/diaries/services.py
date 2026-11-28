"""Domain services for English versions and daily provider limits."""

import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from services.audio import remove_private_bytes, write_private_bytes
from services.pronunciation import (
    analyze_sentence,
    ipa_for_word,
    normalize_word,
    syllable_hint,
)
from services.text import split_english_sentences
from services.translation import TranslationPair, get_translator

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
    text_hash,
)

_WORD_LOOKUP_RE = re.compile(r"^[A-Za-z][A-Za-z'’\-]{0,119}$")


def lookup_word(user, query: str) -> WordLookup:
    """Return a cached dictionary entry, translating a new word when needed."""
    cleaned = (query or "").strip()
    if not cleaned:
        raise ValidationError("请输入英文单词。")
    if not _WORD_LOOKUP_RE.match(cleaned):
        raise ValidationError("请输入单个英文单词（字母、撇号或连字符）。")

    normalized = normalize_word(cleaned)
    existing = WordLookup.objects.filter(word=normalized).first()
    if existing is not None:
        return existing

    translator = get_translator()
    consume_word_lookup_quota(user, len(cleaned))
    translation = translator.translate_word(cleaned)
    ipa = ipa_for_word(normalized) or ""
    ipa_uk = ipa_for_word(normalized, "uk") or ""
    syllables = syllable_hint(cleaned)
    try:
        return WordLookup.objects.create(
            word=normalized,
            display_word=cleaned,
            ipa=ipa,
            ipa_uk=ipa_uk,
            syllables=syllables,
            translation=translation.translation,
            part_of_speech=translation.part_of_speech[:40],
            senses=[
                {"pos": sense.pos, "meaning": sense.meaning}
                for sense in translation.senses
            ],
            provider=translator.source,
            model=translator.model,
        )
    except IntegrityError:
        return WordLookup.objects.get(word=normalized)


def ensure_word_senses(user, lookup: WordLookup) -> str:
    """Fill structured senses for an older cached entry when first needed."""
    if lookup.senses:
        return ""
    translator = get_translator()
    consume_word_lookup_quota(user, len(lookup.display_word))
    translation = translator.translate_word(lookup.display_word)
    senses = [
        {"pos": sense.pos, "meaning": sense.meaning}
        for sense in translation.senses
    ]
    if not senses and translation.translation.strip():
        senses = [
            {
                "pos": translation.part_of_speech[:24],
                "meaning": translation.translation.strip()[:300],
            }
        ]
    if not senses:
        return "这个单词暂时没有可用的中文释义。"
    lookup.translation = translation.translation
    lookup.part_of_speech = translation.part_of_speech[:40]
    lookup.senses = senses
    lookup.provider = translator.source
    lookup.model = translator.model
    lookup.save(
        update_fields=[
            "translation",
            "part_of_speech",
            "senses",
            "provider",
            "model",
        ]
    )
    return ""


class TranslationQuotaExceeded(Exception):
    """The user has reached the configured daily translation request limit."""


class WordLookupQuotaExceeded(Exception):
    """The user has reached the configured daily word lookup limit."""


class TTSQuotaExceeded(Exception):
    """The user has reached the configured daily TTS character limit."""


class AssessmentQuotaExceeded(Exception):
    """The user has reached the configured daily assessment request limit."""


class OCRQuotaExceeded(Exception):
    """The user has reached the configured daily photo OCR request limit."""


def consume_translation_quota(user, char_count: int) -> None:
    """Reserve one translation request before making an external paid call."""
    limit = settings.TRANSLATION_DAILY_REQUEST_LIMIT
    today = timezone.localdate()
    with transaction.atomic():
        counter, _ = UsageCounter.objects.select_for_update().get_or_create(
            user=user,
            date=today,
            feature="translation",
        )
        if counter.request_count >= limit:
            raise TranslationQuotaExceeded(
                f"今天最多翻译 {limit} 次，请明天再试。"
            )
        counter.request_count += 1
        counter.char_count += max(0, char_count)
        counter.save(update_fields=["request_count", "char_count"])


def consume_word_lookup_quota(user, char_count: int) -> None:
    """Reserve one word lookup; word clicks should not exhaust diary translation quota."""
    limit = settings.WORD_LOOKUP_DAILY_REQUEST_LIMIT
    today = timezone.localdate()
    with transaction.atomic():
        counter, _ = UsageCounter.objects.select_for_update().get_or_create(
            user=user,
            date=today,
            feature="word_lookup",
        )
        if counter.request_count >= limit:
            raise WordLookupQuotaExceeded(
                f"今天最多查词 {limit} 次，请明天再试。"
            )
        counter.request_count += 1
        counter.char_count += max(0, char_count)
        counter.save(update_fields=["request_count", "char_count"])


def consume_tts_quota(user, char_count: int) -> None:
    """Reserve TTS characters before generating a paid or mock audio file."""
    limit = settings.TTS_DAILY_CHAR_LIMIT
    today = timezone.localdate()
    requested = max(0, char_count)
    with transaction.atomic():
        counter, _ = UsageCounter.objects.select_for_update().get_or_create(
            user=user,
            date=today,
            feature="tts",
        )
        if counter.char_count + requested > limit:
            raise TTSQuotaExceeded(f"今天示范朗读字符额度为 {limit}，请明天再试。")
        counter.request_count += 1
        counter.char_count += requested
        counter.save(update_fields=["request_count", "char_count"])


def consume_assessment_quota(user, word: str) -> None:
    """Reserve one word assessment before making an external paid call."""
    limit = settings.ASSESSMENT_DAILY_REQUEST_LIMIT
    today = timezone.localdate()
    with transaction.atomic():
        counter, _ = UsageCounter.objects.select_for_update().get_or_create(
            user=user,
            date=today,
            feature="assessment",
        )
        if counter.request_count >= limit:
            raise AssessmentQuotaExceeded(
                f"今天最多测评 {limit} 次，请明天再试。"
            )
        counter.request_count += 1
        counter.char_count += len(word or "")
        counter.save(update_fields=["request_count", "char_count"])


def consume_ocr_quota(user) -> None:
    """Reserve one photo OCR request before making an external paid call."""
    limit = settings.OCR_DAILY_REQUEST_LIMIT
    today = timezone.localdate()
    with transaction.atomic():
        counter, _ = UsageCounter.objects.select_for_update().get_or_create(
            user=user,
            date=today,
            feature="ocr",
        )
        if counter.request_count >= limit:
            raise OCRQuotaExceeded(
                f"今天最多识别 {limit} 张照片，请明天再试。"
            )
        counter.request_count += 1
        counter.save(update_fields=["request_count"])


def create_ocr_diary(
    *,
    owner,
    pairs: list[TranslationPair],
    title: str = "",
    provider_model: str = "",
):
    """Create a diary and English version from OCR English/Chinese pairs."""
    if not pairs:
        raise ValidationError("识别结果为空，无法生成练习。")
    chinese_text = "\n".join(
        (pair.chinese or "").strip() for pair in pairs
    ).strip()
    if not chinese_text:
        raise ValidationError("翻译结果为空，无法生成练习。")
    cleaned_title = (title or "").strip()
    if len(cleaned_title) > 100:
        raise ValidationError("标题不能超过 100 个字符。")

    with transaction.atomic():
        diary = DiaryEntry.objects.create(
            owner=owner,
            entry_date=timezone.localdate(),
            title=cleaned_title,
            chinese_text=chinese_text,
        )
        version = create_aligned_english_version(
            diary,
            pairs,
            source=EnglishVersion.Source.OCR,
            provider_model=provider_model,
        )
    return diary, version


def create_pronunciation_attempt(
    *,
    owner,
    word_token=None,
    lookup=None,
    data: bytes,
    duration_ms: int,
    result,
) -> PronunciationAttempt:
    """Store a private word recording and its assessment result atomically."""
    if (word_token is None) == (lookup is None):
        raise ValueError("Exactly one assessment target is required")
    sentence = word_token.sentence if word_token is not None else None
    target_word = (
        word_token.surface if word_token is not None else lookup.display_word
    )
    relative_path, digest, byte_size = write_private_bytes(
        owner_id=owner.pk,
        purpose="assessments",
        data=data,
        extension="wav",
    )
    try:
        with transaction.atomic():
            asset = AudioAsset.objects.create(
                owner=owner,
                sentence=sentence,
                purpose=AudioAsset.Purpose.ASSESSMENT,
                relative_path=relative_path,
                content_type="audio/wav",
                byte_size=byte_size,
                duration_ms=duration_ms,
                sha256=digest,
            )
            return PronunciationAttempt.objects.create(
                owner=owner,
                word_token=word_token,
                lookup=lookup,
                audio=asset,
                target_word=target_word,
                provider=result.provider,
                model=result.model,
                overall_score=result.overall_score,
                accuracy=result.accuracy,
                fluency=result.fluency,
                completeness=result.completeness,
                match_tag=result.match_tag,
                detail=result.detail,
            )
    except Exception:
        remove_private_bytes(relative_path)
        raise


def create_recording(
    *,
    owner,
    sentence: Sentence,
    data: bytes,
    duration_ms: int,
) -> Recording:
    """Store a validated WAV recording and its private audio row atomically."""
    relative_path, digest, byte_size = write_private_bytes(
        owner_id=owner.pk,
        purpose="recordings",
        data=data,
        extension="wav",
    )
    try:
        with transaction.atomic():
            asset = AudioAsset.objects.create(
                owner=owner,
                sentence=sentence,
                purpose=AudioAsset.Purpose.RECORDING,
                relative_path=relative_path,
                content_type="audio/wav",
                byte_size=byte_size,
                duration_ms=duration_ms,
                sha256=digest,
            )
            return Recording.objects.create(
                owner=owner,
                sentence=sentence,
                audio=asset,
                target_text=sentence.text,
                duration_ms=duration_ms,
            )
    except Exception:
        remove_private_bytes(relative_path)
        raise


def create_tts_render(
    *,
    owner,
    sentence: Sentence,
    result,
    speed: str,
    style: str,
    cache_key: str,
) -> TtsRender:
    """Store generated TTS audio privately, rolling back the file on DB failure."""
    relative_path, digest, byte_size = write_private_bytes(
        owner_id=owner.pk,
        purpose="tts",
        data=result.data,
        extension=result.extension,
    )
    try:
        with transaction.atomic():
            asset = AudioAsset.objects.create(
                owner=owner,
                sentence=sentence,
                purpose=AudioAsset.Purpose.TTS,
                relative_path=relative_path,
                content_type=result.content_type,
                byte_size=byte_size,
                duration_ms=result.duration_ms,
                sha256=digest,
            )
            return TtsRender.objects.create(
                owner=owner,
                sentence=sentence,
                audio=asset,
                speed=speed,
                style=style,
                voice=result.voice,
                provider=result.provider,
                model=result.model,
                cache_key=cache_key,
                char_count=len(sentence.text),
                timings=list(result.timings),
            )
    except Exception:
        remove_private_bytes(relative_path)
        raise


def _create_version_with_sentences(
    diary: DiaryEntry,
    specs: list[tuple[str, str, int | None]],
    *,
    source: str,
    provider_model: str = "",
) -> EnglishVersion:
    """Create an immutable version from (english, chinese, chinese_ordinal) rows."""
    if source not in EnglishVersion.Source.values:
        raise ValueError("Unknown English version source")
    if not specs:
        raise ValidationError("英文内容为空，无法建立练习句子。")

    with transaction.atomic():
        locked_diary = DiaryEntry.objects.select_for_update().get(pk=diary.pk)
        latest_no = (
            locked_diary.english_versions.aggregate(max_no=Max("version_no"))["max_no"]
            or 0
        )
        version = EnglishVersion.objects.create(
            diary=locked_diary,
            version_no=latest_no + 1,
            english_text="\n".join(english for english, _, _ in specs),
            source=source,
            provider_model=provider_model[:100],
            source_chinese_hash=text_hash(locked_diary.chinese_text),
        )
        for sentence_index, (sentence_text, chinese_text, chinese_ordinal) in enumerate(
            specs
        ):
            sentence = Sentence.objects.create(
                version=version,
                ordinal=sentence_index,
                text=sentence_text,
                chinese_text=chinese_text,
                chinese_ordinal=chinese_ordinal,
            )
            tokens = analyze_sentence(sentence_text)
            WordToken.objects.bulk_create(
                [
                    WordToken(
                        sentence=sentence,
                        ordinal=token_index,
                        surface=token.surface,
                        ipa=token.ipa,
                        ipa_uk=ipa_for_word(token.normalized, "uk") or "",
                        source=token.source,
                    )
                    for token_index, token in enumerate(tokens)
                ]
            )
        DiaryEntry.objects.filter(pk=locked_diary.pk).update(updated_at=timezone.now())
    return version


def create_word_tts_render(
    *,
    owner,
    sentence=None,
    lookup=None,
    word: str,
    result,
    cache_key: str,
    timings=(),
) -> WordTtsRender:
    """Store a per-user word pronunciation and roll back the file on DB failure."""
    if (sentence is None) == (lookup is None):
        raise ValueError("Exactly one word TTS target is required")
    relative_path, digest, byte_size = write_private_bytes(
        owner_id=owner.pk,
        purpose="word_tts",
        data=result.data,
        extension=result.extension,
    )
    try:
        with transaction.atomic():
            asset = AudioAsset.objects.create(
                owner=owner,
                sentence=sentence,
                purpose=AudioAsset.Purpose.WORD_TTS,
                relative_path=relative_path,
                content_type=result.content_type,
                byte_size=byte_size,
                duration_ms=result.duration_ms,
                sha256=digest,
            )
            return WordTtsRender.objects.create(
                owner=owner,
                sentence=sentence,
                lookup=lookup,
                audio=asset,
                target_word=word,
                provider=result.provider,
                model=result.model,
                voice=result.voice,
                style=result.style,
                cache_key=cache_key,
                char_count=len(word),
                timings=list(timings or ()),
            )
    except Exception:
        remove_private_bytes(relative_path)
        raise


def create_diary_read_aloud(
    *,
    owner,
    version,
    speed: str,
    accent: str = "us",
    sentence,
    result,
    timings,
    char_count: int,
) -> DiaryReadAloud:
    """Store a private full-diary read-aloud and its word timings atomically."""
    if accent not in DiaryReadAloud.Accent.values:
        raise ValueError("Unknown read-aloud accent")
    relative_path, digest, byte_size = write_private_bytes(
        owner_id=owner.pk,
        purpose="diary_tts",
        data=result.data,
        extension=result.extension,
    )
    try:
        with transaction.atomic():
            asset = AudioAsset.objects.create(
                owner=owner,
                sentence=sentence,
                purpose=AudioAsset.Purpose.DIARY_TTS,
                relative_path=relative_path,
                content_type=result.content_type,
                byte_size=byte_size,
                duration_ms=result.duration_ms,
                sha256=digest,
            )
            return DiaryReadAloud.objects.create(
                owner=owner,
                version=version,
                speed=speed,
                accent=accent,
                audio=asset,
                provider=result.provider,
                model=result.model,
                voice=result.voice,
                style=result.style,
                char_count=char_count,
                timings=list(timings),
            )
    except Exception:
        remove_private_bytes(relative_path)
        raise


def create_english_version(
    diary: DiaryEntry,
    english_text: str,
    *,
    source: str,
    provider_model: str = "",
) -> EnglishVersion:
    """Create an immutable English version without Chinese sentence alignment."""
    sentences = split_english_sentences(english_text)
    if not sentences:
        raise ValidationError("英文内容为空，无法建立练习句子。")
    return _create_version_with_sentences(
        diary,
        [(sentence, "", None) for sentence in sentences],
        source=source,
        provider_model=provider_model,
    )


def create_aligned_english_version(
    diary: DiaryEntry,
    pairs: list[TranslationPair],
    *,
    source: str,
    provider_model: str = "",
) -> EnglishVersion:
    """Create a version whose English sentences keep their Chinese source group."""
    if not pairs:
        raise ValidationError("翻译结果为空，无法建立练习句子。")

    specs: list[tuple[str, str, int | None]] = []
    for chinese_ordinal, pair in enumerate(pairs):
        chinese = (pair.chinese or "").strip()
        english = (pair.english or "").strip()
        if not chinese or not english:
            raise ValidationError("翻译结果包含空句子，无法建立练习句子。")
        english_sentences = split_english_sentences(english)
        if not english_sentences:
            raise ValidationError("英文内容为空，无法建立练习句子。")
        for sentence in english_sentences:
            specs.append((sentence, chinese, chinese_ordinal))

    return _create_version_with_sentences(
        diary,
        specs,
        source=source,
        provider_model=provider_model,
    )

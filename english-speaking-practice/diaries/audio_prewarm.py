"""Pre-generate word and sentence audio in the background.

The detail page and the word card can prefetch, but the first click still waits
for Azure on a brand-new sentence.  When a translation/version is created (and
when an existing diary is opened) this module warms the current accent's normal
sentence audio and each unique word's IPA audio so later clicks hit the cache.
"""

from __future__ import annotations

import logging
from threading import Lock, Thread
from xml.sax.saxutils import escape, quoteattr

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, close_old_connections, transaction

from services.pronunciation import ipa_for_word, normalize_word
from services.tts import TTSError, get_tts_provider, tts_cache_key

from .models import DiaryEntry, EnglishVersion, TtsRender, WordTtsRender
from .services import create_tts_render, create_word_tts_render


logger = logging.getLogger(__name__)
_inflight: set[tuple[int, str, str]] = set()
_inflight_lock = Lock()


def _cache_key(user_id: int, version_id, accent: str) -> str:
    return f"audio-prewarm:{user_id}:{version_id}:{accent}"


def start_audio_prewarm(user_id: int, version_id, accent: str) -> bool:
    """Start one background warm-up per user/version/accent."""
    if not getattr(settings, "AUDIO_PREWARM_ENABLED", True):
        return False
    key = _cache_key(user_id, version_id, accent)
    if cache.get(key):
        return False
    signature = (user_id, str(version_id), accent)
    with _inflight_lock:
        if signature in _inflight:
            return False
        _inflight.add(signature)

    def run() -> None:
        close_old_connections()
        try:
            missing = prewarm_version_audio(user_id, version_id, accent)
            if missing == 0:
                cache.set(key, True, 86400)
        except Exception:
            logger.exception(
                "Audio prewarm failed for version %s accent %s",
                version_id,
                accent,
            )
        finally:
            close_old_connections()
            with _inflight_lock:
                _inflight.discard(signature)

    Thread(target=run, daemon=True).start()
    return True


def prewarm_version_audio(
    user_id: int,
    version_id,
    accent: str,
) -> int:
    """Generate missing sentence/word audio; return the missing-item count."""
    version = (
        EnglishVersion.objects.select_related("diary")
        .filter(pk=version_id, diary__owner_id=user_id)
        .first()
    )
    if version is None:
        return 1
    user = version.diary.owner
    try:
        provider = get_tts_provider(accent)
    except TTSError as exc:
        logger.warning("Audio prewarm provider unavailable: %s", exc)
        return 1

    sentences = list(version.sentences.order_by("ordinal"))
    missing = 0

    for sentence in sentences:
        style = "natural"
        speed = "normal"
        cache_key = tts_cache_key(
            provider=provider.provider,
            model=provider.model,
            voice=provider.voice,
            style=style,
            speed=speed,
            rate=provider.speech_rate(speed),
            text=sentence.text,
        )
        if TtsRender.objects.filter(
            owner=user, cache_key=cache_key
        ).exists():
            continue
        try:
            result = provider.synthesize(
                sentence.text,
                speed=speed,
                style=style,
                enable_subtitles=True,
            )
            create_tts_render(
                owner=user,
                sentence=sentence,
                result=result,
                speed=speed,
                style=style,
                cache_key=cache_key,
            )
        except (TTSError, IntegrityError):
            missing += 1
            logger.warning(
                "Could not prewarm sentence %s", sentence.id
            )
        except Exception:
            missing += 1
            logger.exception(
                "Unexpected sentence prewarm failure %s", sentence.id
            )

    seen_words: set[str] = set()
    supports_ipa = (
        provider.provider == "azure"
        and hasattr(provider, "synthesize_ipa_ssml")
    )
    if supports_ipa:
        language = (
            "en-GB"
            if provider.voice.startswith("en-GB")
            else "en-US"
        )
        for sentence in sentences:
            for token in sentence.tokens.order_by("ordinal"):
                word = token.surface
                normalized = normalize_word(word)
                if not normalized or normalized in seen_words:
                    continue
                ipa = (
                    ipa_for_word(normalized, accent)
                    or (
                        token.ipa_uk
                        if accent == "uk"
                        else token.ipa
                    )
                    or ""
                )
                if not ipa:
                    continue
                cache_key = tts_cache_key(
                    provider=provider.provider,
                    model=provider.model,
                    voice=provider.voice,
                    style="word_ipa",
                    speed="word",
                    rate=provider.speech_rate("word"),
                    text=word,
                    context=f"word-ipa:v1|{ipa}",
                )
                if WordTtsRender.objects.filter(
                    owner=user, cache_key=cache_key
                ).exists():
                    seen_words.add(normalized)
                    continue
                ssml = (
                    '<speak version="1.0" '
                    'xmlns="http://www.w3.org/2001/10/synthesis" '
                    f'xml:lang="{language}">'
                    f"<voice name={quoteattr(provider.voice)}>"
                    f'<phoneme alphabet="ipa" ph={quoteattr(ipa)}>'
                    f"{escape(word)}</phoneme></voice></speak>"
                )
                try:
                    result = provider.synthesize_ipa_ssml(
                        ssml,
                        speed="word",
                        style="word_ipa",
                    )
                    with transaction.atomic():
                        create_word_tts_render(
                            owner=user,
                            sentence=sentence,
                            word=word,
                            result=result,
                            cache_key=cache_key,
                        )
                    seen_words.add(normalized)
                except (TTSError, IntegrityError):
                    missing += 1
                    logger.warning(
                        "Could not prewarm word %r", word
                    )
                except Exception:
                    missing += 1
                    logger.exception(
                        "Unexpected word prewarm failure %r", word
                    )

    logger.info(
        "Audio prewarm version=%s accent=%s sentences=%s missing=%s",
        version_id,
        accent,
        len(sentences),
        missing,
    )
    return missing


def prewarm_current_diaries() -> int:
    """Warm every current diary for its owner's accent; return missing count."""
    missing = 0
    for diary in DiaryEntry.objects.select_related("owner"):
        version = diary.current_version
        if version is None:
            continue
        missing += prewarm_version_audio(
            diary.owner_id,
            version.id,
            diary.owner.accent,
        )
    return missing

"""Microsoft Azure AI Speech adapter for words, sentences and full diaries."""

from __future__ import annotations

import array
import io
import wave
from xml.sax.saxutils import escape

try:
    import azure.cognitiveservices.speech as speechsdk
except ImportError:  # pragma: no cover - optional dependency
    speechsdk = None

from .tts import TTSError, TTSResult, _normalize_wav_sizes, _wav_duration_ms


def _trim_trailing_silence(
    data: bytes,
    *,
    keep_ms: int = 100,
    threshold_ratio: float = 0.01,
) -> bytes:
    """Trim Azure's long trailing silence from the returned WAV.

    Azure normally appends about a second of silence.  Keeping a short tail
    makes isolated-word playback feel prompt; leading silence is preserved so
    word-boundary offsets stay aligned.
    """
    try:
        with wave.open(io.BytesIO(data), "rb") as source:
            params = source.getparams()
            frames = source.readframes(source.getnframes())
    except (wave.Error, EOFError):
        return data
    if params.nchannels != 1 or params.sampwidth != 2 or not frames:
        return data
    samples = array.array("h")
    samples.frombytes(frames)
    if not samples:
        return data
    peak = max(abs(sample) for sample in samples)
    threshold = max(1, int(peak * threshold_ratio))
    last_voiced = len(samples) - 1
    while last_voiced >= 0 and abs(samples[last_voiced]) <= threshold:
        last_voiced -= 1
    if last_voiced < 0:
        return data
    keep_frames = int(params.framerate * keep_ms / 1000)
    cutoff = min(len(samples), last_voiced + 1 + keep_frames)
    if len(samples) - cutoff < int(params.framerate * 0.2):
        return data
    trimmed = samples[:cutoff].tobytes()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setparams(params)
        output.writeframes(trimmed)
    return buffer.getvalue()


def trim_phoneme_audio(data: bytes) -> bytes:
    """Trim trailing noise from a single-phoneme Azure WAV."""
    return _trim_trailing_silence(data, threshold_ratio=0.08)


class AzureTTSProvider:
    """Synchronous wrapper around the official Azure Speech SDK.

    The SDK is used instead of the REST endpoint because it also emits word
    boundary events; the existing full-diary karaoke needs those timings.
    """

    provider = "azure"
    model = "azure-speech"

    def __init__(
        self,
        *,
        key: str,
        region: str,
        voice: str,
        timeout: int = 60,
    ):
        if speechsdk is None:
            raise TTSError("Azure 语音组件尚未安装，请稍后再试。")
        if not key or not region or not voice:
            raise TTSError("Azure 语音服务尚未配置完整凭据或音色。")
        self.key = key
        self.region = region
        self.voice = voice
        self.timeout = timeout

    def speech_rate(self, speed: str) -> int:
        # The UI applies 0.8x playback for slow reading. Keep one synthesis
        # rate so cached normal/slow audio stays reusable.
        return 100

    def _speech_config(self):
        config = speechsdk.SpeechConfig(
            subscription=self.key,
            region=self.region,
        )
        config.speech_synthesis_voice_name = self.voice
        config.set_speech_synthesis_output_format(
            speechsdk.SpeechSynthesisOutputFormat.Riff24Khz16BitMonoPcm
        )
        config.set_property(
            speechsdk.PropertyId.SpeechServiceConnection_EndSilenceTimeoutMs,
            "30000",
        )
        return config

    def _ssml(self, text: str) -> str:
        language = "en-GB" if self.voice.startswith("en-GB") else "en-US"
        return (
            '<speak version="1.0" '
            'xmlns="http://www.w3.org/2001/10/synthesis" '
            f'xml:lang="{language}">'
            f'<voice name="{self.voice}">'
            '<prosody rate="0%">'
            f"{escape(text)}"
            "</prosody>"
            "</voice>"
            "</speak>"
        )

    def _speak_ssml(
        self,
        ssml_text: str,
        *,
        style: str,
        enable_subtitles: bool = False,
    ) -> TTSResult:
        if not (ssml_text or "").strip():
            raise TTSError("没有可朗读的文字。")

        timings: list[dict] = []
        try:
            synthesizer = speechsdk.SpeechSynthesizer(
                self._speech_config(),
                None,
            )
            if enable_subtitles:

                def on_word_boundary(event):
                    if (
                        getattr(event, "boundary_type", None)
                        != speechsdk.SpeechSynthesisBoundaryType.Word
                    ):
                        return
                    word = (getattr(event, "text", "") or "").strip()
                    if not word:
                        return
                    try:
                        start_ms = int(event.audio_offset) // 10_000
                        duration_ms = int(
                            event.duration.total_seconds() * 1000
                        )
                    except (AttributeError, TypeError, ValueError):
                        return
                    start_ms = max(0, start_ms)
                    end_ms = max(start_ms + 1, start_ms + duration_ms)
                    timings.append(
                        {
                            "word": word,
                            "start_ms": start_ms,
                            "end_ms": end_ms,
                        }
                    )

                synthesizer.synthesis_word_boundary.connect(on_word_boundary)

            result = synthesizer.speak_ssml_async(ssml_text).get()
            if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
                details = getattr(result, "cancellation_details", None)
                reason = getattr(details, "reason", None)
                if reason == speechsdk.CancellationReason.Error:
                    raise TTSError("Azure 语音合成失败，请检查 Key、区域和额度。")
                raise TTSError("Azure 语音合成未完成，请稍后再试。")
            audio = _trim_trailing_silence(
                _normalize_wav_sizes(result.audio_data)
            )
        except TTSError:
            raise
        except Exception as exc:
            raise TTSError("Azure 语音服务暂时不可用，请稍后再试。") from exc

        if not audio:
            raise TTSError("Azure 语音服务没有返回音频，请稍后再试。")

        ordered = tuple(
            sorted(
                timings,
                key=lambda item: (item["start_ms"], item["end_ms"]),
            )
        )
        return TTSResult(
            data=audio,
            content_type="audio/wav",
            extension="wav",
            duration_ms=_wav_duration_ms(audio, 24_000),
            provider=self.provider,
            model=self.model,
            voice=self.voice,
            style=style,
            timings=ordered,
        )

    def synthesize(
        self,
        text: str,
        *,
        speed: str,
        style: str,
        context_text: str = "",
        enable_subtitles: bool = False,
    ) -> TTSResult:
        if not (text or "").strip():
            raise TTSError("没有可朗读的文字。")
        return self._speak_ssml(
            self._ssml(text),
            style=style,
            enable_subtitles=enable_subtitles,
        )

    def synthesize_ipa_ssml(
        self,
        ssml_text: str,
        *,
        speed: str,
        style: str,
        enable_subtitles: bool = False,
    ) -> TTSResult:
        """Synthesize an already-built IPA SSML document (syllable demo)."""
        return self._speak_ssml(
            ssml_text,
            style=style,
            enable_subtitles=enable_subtitles,
        )

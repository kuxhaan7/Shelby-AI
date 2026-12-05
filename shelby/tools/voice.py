"""ElevenLabs voice: speech-to-text and text-to-speech.

Unlike the other modules here, these aren't offered to the model. The web UI's mic and
speaker buttons reach them through the /stt and /tts routes.
"""

from __future__ import annotations

import logging
import os
from io import BytesIO

log = logging.getLogger(__name__)



def _setting(name: str, default: str) -> str:
    """An environment setting, or the default when it is unset, blank, or still the REPLACE_ME
    placeholder that Terraform puts in every Secret Manager slot nobody has filled in."""
    value = (os.getenv(name) or "").strip()
    return default if not value or value == "REPLACE_ME" else value


# "Adam" is a premade voice that works on the ElevenLabs free tier. Override with ELEVENLABS_VOICE_ID.
DEFAULT_VOICE_ID = _setting("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB")
DEFAULT_MODEL = _setting("ELEVENLABS_MODEL", "eleven_turbo_v2_5")

# Map browser mime types to a filename ElevenLabs accepts.
_EXT_BY_MIME = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/flac": "flac",
}

NO_KEY = "ELEVENLABS_API_KEY is not set in environment"


def transcribe(audio_bytes: bytes, mime_type: str = "audio/webm") -> tuple[str | None, str | None]:
    """Transcribe audio bytes to text. Returns (text, error_msg).

    text is None on any failure; error_msg carries the reason so the caller
    can surface it instead of a generic 'could not transcribe'.
    """
    api_key = os.getenv("ELEVENLABS_API_KEY")
    if not api_key:
        return None, NO_KEY

    # Strip any codecs parameter (e.g. "audio/webm;codecs=opus") so the mime
    # lookup and the ElevenLabs Content-Type header both match.
    base_mime = (mime_type or "audio/webm").split(";", 1)[0].strip().lower()
    ext = _EXT_BY_MIME.get(base_mime, "webm")

    try:
        from elevenlabs.client import ElevenLabs
        client = ElevenLabs(api_key=api_key)
        buf = BytesIO(audio_bytes)
        filename = f"voice.{ext}"
        buf.name = filename
        result = client.speech_to_text.convert(
            file=(filename, buf, base_mime),
            model_id="scribe_v1",
            file_format="other",
        )
        text = (result.text or "").strip()
        if not text:
            return None, "ElevenLabs returned an empty transcript (recording may be silent or too short)"
        return text, None
    except Exception as exc:
        log.exception("ElevenLabs STT failed (mime=%s ext=%s size=%d)", base_mime, ext, len(audio_bytes))
        return None, f"{type(exc).__name__}: {str(exc)[:400]}"


def synthesise_mp3(text: str) -> tuple[bytes | None, str | None]:
    """Convert text to MP3 bytes (browser-friendly). Returns (audio_bytes, error_msg)."""
    api_key = os.getenv("ELEVENLABS_API_KEY")
    if not api_key:
        return None, NO_KEY

    max_chars = int(os.getenv("ELEVENLABS_MAX_CHARS", "3000"))
    if len(text) > max_chars:
        text = text[:max_chars] + "…"

    try:
        from elevenlabs.client import ElevenLabs
        client = ElevenLabs(api_key=api_key)
        mp3_chunks = client.text_to_speech.convert(
            voice_id=DEFAULT_VOICE_ID,
            text=text,
            model_id=DEFAULT_MODEL,
            output_format="mp3_44100_128",
        )
        mp3_bytes = b"".join(mp3_chunks)
        if not mp3_bytes:
            return None, "ElevenLabs returned empty audio"
        return mp3_bytes, None
    except Exception as exc:
        log.error("ElevenLabs TTS API error: %s", exc)
        return None, f"ElevenLabs API error: {exc}"

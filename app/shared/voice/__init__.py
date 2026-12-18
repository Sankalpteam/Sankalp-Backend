"""Voice: speech in, the same assistant, speech out."""

from app.shared.voice.gateway import (
    SpeechProvider,
    SpeechUnavailable,
    transcribe,
    speak,
    voice_enabled,
)

__all__ = ["SpeechProvider", "SpeechUnavailable", "transcribe", "speak", "voice_enabled"]

"""The voice and model settings fall back to defaults when unset, blank, or the REPLACE_ME placeholder."""

import importlib

import pytest

from shelby.tools import voice

ADAM = "pNInz6obpgDQGcFmaJgB"


@pytest.fixture(autouse=True)
def restore():
    yield
    importlib.reload(voice)


@pytest.mark.parametrize("raw", [None, "", "   ", "REPLACE_ME", " REPLACE_ME "])
def test_an_unset_blank_or_placeholder_voice_uses_the_default(monkeypatch, raw):
    if raw is None:
        monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)
    else:
        monkeypatch.setenv("ELEVENLABS_VOICE_ID", raw)
    assert importlib.reload(voice).DEFAULT_VOICE_ID == ADAM


def test_a_real_voice_id_is_used(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", " gEhI0g46Q9HdnsfoYEVj ")
    assert importlib.reload(voice).DEFAULT_VOICE_ID == "gEhI0g46Q9HdnsfoYEVj"


def test_the_model_ignores_the_placeholder_too(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_MODEL", "REPLACE_ME")
    assert importlib.reload(voice).DEFAULT_MODEL == "eleven_turbo_v2_5"

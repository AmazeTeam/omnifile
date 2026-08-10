"""ImageAnalysisConfig.api_keys: sourced from GROQ_API_KEYS (comma-separated),
the same single source every Groq-backed stage reads. No network."""
from __future__ import annotations

from omnifile.config.image_analysis import ImageAnalysisConfig


def test_explicit_api_keys_are_used_as_given():
    cfg = ImageAnalysisConfig(api_keys=["k1", "k2"])
    assert cfg.api_keys == ["k1", "k2"]


def test_groq_api_keys_env_var_parsed_as_default(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEYS", "gsk_one, gsk_two ,, gsk_three")
    cfg = ImageAnalysisConfig()  # default_factory reads the env at construction
    assert cfg.api_keys == ["gsk_one", "gsk_two", "gsk_three"]


def test_groq_api_keys_env_unset_defaults_to_empty_list(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEYS", raising=False)
    cfg = ImageAnalysisConfig()
    assert cfg.api_keys == []


def test_for_ollama_preset_uses_single_local_key(monkeypatch):
    # Isolate from a real GROQ_API_KEYS in .env: for_ollama sets api_keys
    # explicitly, so this just confirms it doesn't fall through to the env.
    monkeypatch.delenv("GROQ_API_KEYS", raising=False)
    cfg = ImageAnalysisConfig.for_ollama()
    assert cfg.api_keys == ["ollama"]

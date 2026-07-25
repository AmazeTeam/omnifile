"""ImageAnalysisConfig.resolved_api_keys() precedence: explicit/env list, then
the single-key fallback, then a safe placeholder. No network."""
from __future__ import annotations

from omnifile.config.image_analysis import ImageAnalysisConfig


def test_explicit_api_keys_take_precedence_over_single_key():
    cfg = ImageAnalysisConfig(api_keys=["k1", "k2"], api_key="single")
    assert cfg.resolved_api_keys() == ["k1", "k2"]


def test_falls_back_to_single_api_key_when_no_list(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEYS", raising=False)
    cfg = ImageAnalysisConfig(api_keys=[], api_key="single-key")
    assert cfg.resolved_api_keys() == ["single-key"]


def test_falls_back_to_placeholder_when_nothing_set(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEYS", raising=False)
    cfg = ImageAnalysisConfig(api_keys=[], api_key=None)
    assert cfg.resolved_api_keys() == ["missing"]


def test_groq_api_keys_env_var_parsed_as_default(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEYS", "gsk_one, gsk_two ,, gsk_three")
    cfg = ImageAnalysisConfig()  # default_factory reads the env at construction
    assert cfg.resolved_api_keys() == ["gsk_one", "gsk_two", "gsk_three"]


def test_groq_api_keys_env_unset_defaults_to_empty_list(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEYS", raising=False)
    cfg = ImageAnalysisConfig()
    assert cfg.api_keys == []


def test_for_ollama_preset_uses_single_local_key(monkeypatch):
    # Isolate from a real GROQ_API_KEYS in .env: for_ollama only sets api_key,
    # so api_keys still defaults from the environment unless cleared here.
    monkeypatch.delenv("GROQ_API_KEYS", raising=False)
    cfg = ImageAnalysisConfig.for_ollama()
    assert cfg.resolved_api_keys() == ["ollama"]

"""config/groq_keys.py: the single GROQ_API_KEYS parser and placeholder
fallback shared by GenerationConfig and ImageAnalysisConfig. No network."""
from __future__ import annotations

from omnifile.config.groq_keys import load_groq_api_keys, resolve_or_placeholder


def test_parses_comma_separated_keys(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEYS", "gsk_one, gsk_two ,, gsk_three")
    assert load_groq_api_keys() == ["gsk_one", "gsk_two", "gsk_three"]


def test_unset_env_yields_empty_list(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEYS", raising=False)
    assert load_groq_api_keys() == []


def test_resolve_or_placeholder_keeps_real_keys():
    assert resolve_or_placeholder(["k1", "k2"]) == ["k1", "k2"]


def test_resolve_or_placeholder_falls_back_when_empty():
    assert resolve_or_placeholder([]) == ["missing"]

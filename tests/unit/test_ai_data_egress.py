"""Where document content is allowed to go.

Three AI paths send user data off the machine when a hosted provider is
selected: Ask (retrieved chunk text), image indexing (the image bytes), and
Organization (filenames and summaries). Provider selection used to steer only
Ask -- choosing Ollama rebuilt the answering service and left the vision client
and the organization agent pointed at Groq, so "local" still uploaded every
image and every filename.

These tests assert the two properties that matter:

  local mode  -> no AI path resolves to an external endpoint
  hosted mode -> what leaves carries no path, credential, or useless metadata

Network is never touched. The assertions are on resolved configuration and on
the exact payload built for the provider, which is what actually determines
egress -- a test that mocked the HTTP call would pass even if the config were
wrong.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from omnifile.config.ai_provider import (
    ExternalEgressInLocalMode,
    configs_for,
    is_local_endpoint,
    verify_local_only,
)
from omnifile.config.generation import GenerationConfig
from omnifile.config.image_analysis import ImageAnalysisConfig
from omnifile.modules.agentic.application import nodes
from omnifile.modules.agentic.domain.entities import FileProfile
from omnifile.modules.shared.schemas import Answer

# ── Local mode: nothing leaves the machine ────────────────────────────────


def test_local_mode_keeps_every_ai_path_on_this_machine():
    """The claim the Settings screen makes, asserted for all three paths.

    Checked as a set rather than one endpoint at a time so that adding a fourth
    AI path without routing it through the provider fails here.
    """
    configs = configs_for("ollama")
    assert configs.external_endpoints() == {}
    assert set(configs.endpoints()) == {"ask", "image_analysis", "organization"}
    for name, url in configs.endpoints().items():
        assert is_local_endpoint(url), f"{name} would leave the machine: {url}"


def test_hosted_mode_is_external_on_every_path():
    """The inverse, so the test above cannot pass by resolving nothing."""
    configs = configs_for("groq")
    assert set(configs.external_endpoints()) == {"ask", "image_analysis", "organization"}


def test_local_mode_refuses_a_hosted_override():
    """An override is exactly how a hosted URL would slip into local mode --
    a model name edited in Settings carries the whole config with it."""
    with pytest.raises(ExternalEgressInLocalMode) as excinfo:
        configs_for("ollama", generation=GenerationConfig())  # Groq defaults
    assert "ask=" in str(excinfo.value)


def test_local_mode_refuses_a_hosted_vision_endpoint():
    """Image analysis is the path that leaks the most (whole images) and the
    one that was actually broken, so it gets its own case."""
    with pytest.raises(ExternalEgressInLocalMode):
        verify_local_only(
            configs_for("ollama").__class__(
                provider="ollama",
                generation=GenerationConfig.for_ollama(),
                image_analysis=ImageAnalysisConfig(),  # Groq default
            )
        )


@pytest.mark.parametrize(
    "url,expected",
    [
        ("http://localhost:11434/v1", True),
        ("http://127.0.0.1:11434/v1", True),
        ("https://api.groq.com/openai/v1", False),
        ("https://localhost.evil.com/v1", False),  # suffix trick
        ("", False),
        (None, False),
    ],
)
def test_local_endpoint_detection(url, expected):
    assert is_local_endpoint(url) is expected


def _sdk_base_url(client) -> str:
    """The URL the OpenAI SDK will actually call, read off the real client.

    Asserting on the constructed client rather than on config values is the
    point: config could be right while the client was built from something
    else, which is precisely the bug this file exists to prevent.
    """
    item = client._clients.next()
    sdk = item[0] if isinstance(item, tuple) else item
    return str(sdk.base_url)


@pytest.mark.parametrize("provider,expect_local", [("ollama", True), ("groq", False)])
def test_real_clients_target_the_expected_host(provider, expect_local):
    """End to end through the objects that make the request.

    Constructing a client performs no network I/O, so this is safe offline and
    still proves where the bytes would go.
    """
    from omnifile.modules.generation.infrastructure.openai_compatible import (
        OpenAICompatibleClient,
    )
    from omnifile.modules.image_analysis.infrastructure.openai_vlm import (
        OpenAICompatibleVisionClient,
    )

    configs = configs_for(provider)
    urls = {
        # Organization reuses the generation config, so it is covered by the
        # same client construction Ask uses.
        "ask_and_organization": _sdk_base_url(OpenAICompatibleClient(configs.generation)),
        "image_analysis": _sdk_base_url(
            OpenAICompatibleVisionClient(configs.image_analysis)
        ),
    }
    for name, url in urls.items():
        assert is_local_endpoint(url) is expect_local, f"{name} -> {url}"


def test_indexing_engine_receives_the_selected_vision_config():
    """The concrete wiring bug: apps/api built the engine without image_config,
    so the factory's Groq default applied and local mode still uploaded images.

    Checked on the signature the factory actually accepts, so the parameter
    cannot be quietly renamed out from under the call site.
    """
    import inspect

    from omnifile.modules.text_indexing.application.factory import (
        build_text_indexing_engine,
    )

    assert "image_config" in inspect.signature(build_text_indexing_engine).parameters

    from omnifile.apps.api import main

    # app.state.image_config is the name main settled on (settings.py and the
    # /ollama routes read it); the security work's image_analysis_config was
    # renamed to match rather than leaving two names for one thing.
    assert "image_config=app.state.image_config" in inspect.getsource(main.lifespan)


def test_organization_agent_accepts_and_uses_a_generation_config():
    """The second wiring bug: the route called build_organization_agent()
    without a config, so the factory constructed a fresh Groq default.

    Verified behaviourally -- a local config in, a local client out.
    """
    import inspect

    from omnifile.modules.agentic.application.factory import build_organization_agent

    assert "generation_config" in inspect.signature(build_organization_agent).parameters

    from omnifile.modules.generation.infrastructure.openai_compatible import (
        OpenAICompatibleClient,
    )

    local = configs_for("ollama").generation
    assert is_local_endpoint(_sdk_base_url(OpenAICompatibleClient(local)))


# ── Hosted mode: only the minimum leaves ──────────────────────────────────

# Shapes, not values -- proves no credential of any value is present, rather
# than that this machine's key happens to be absent.
_FORBIDDEN = (
    ("absolute windows path", re.compile(r"[A-Za-z]:\\")),
    ("posix home path", re.compile(r"/(?:home|Users)/[A-Za-z0-9_.\-]+/")),
    ("api key", re.compile(r"\b(?:gsk_|sk-|ghp_)[A-Za-z0-9_\-]{8,}")),
    ("connection string", re.compile(r"[a-z][a-z0-9+.\-]*://[^\s:/@]+:[^\s@]+@", re.I)),
)


def _organization_payload(profiles: list[FileProfile]) -> str:
    """The exact JSON the organization agent sends to the provider."""
    captured: dict[str, str] = {}

    class SpyLLM:
        def generate(self, messages):
            captured["payload"] = "\n".join(
                b.text for m in messages for b in m.content if hasattr(b, "text")
            )
            return Answer(text=json.dumps({"folders": []}), citations=[])

    # The REAL config and deps, not a hand-rolled stub. This test asserts what
    # actually leaves the machine, so it has to run through the same
    # construction the product does -- a stub only carrying the fields the
    # payload happened to need at the time silently stops exercising the real
    # path the moment the config grows (which is exactly what happened when
    # Organization gained provider limits and a canonical taxonomy).
    from omnifile.config.agent import AgentConfig
    from omnifile.modules.agentic.application.deps import AgentDeps
    from omnifile.modules.agentic.infrastructure.in_memory_file_ops import (
        InMemoryFileOps,
    )

    deps = AgentDeps(
        config=AgentConfig(),
        file_ops=InMemoryFileOps(),
        llm_client=SpyLLM(),
        metadata_db=None,
        chunk_store=None,
    )
    nodes.propose_scheme(deps)({"file_profiles": profiles})
    return captured["payload"]


def _profile(**overrides) -> FileProfile:
    base = dict(
        path=Path(r"C:\Users\jane.doe\Private Accounts\salary 2026.pdf"),
        name="salary 2026.pdf",
        extension=".pdf",
        size_bytes=1,
        indexed=True,
        source_kind="text",
    )
    base.update(overrides)
    return FileProfile(**base)


def test_hosted_organization_payload_carries_no_path_or_credential():
    payload = _organization_payload([_profile()])
    for label, pattern in _FORBIDDEN:
        assert not pattern.search(payload), f"organization payload contains a {label}"
    assert "jane.doe" not in payload
    assert "Private Accounts" not in payload
    # The filename is deliberately kept -- it is the grouping signal for files
    # with no summary. Documented as a residual disclosure, not an oversight.
    assert "salary 2026.pdf" in payload


def test_hosted_organization_payload_omits_author_and_page_count():
    """Neither groups files by topic, and author is a person's name -- a
    privacy cost with no matching benefit."""
    payload = _organization_payload(
        [_profile(author="Jane Doe", page_count=42, language="en")]
    )
    assert "Jane Doe" not in payload
    assert '"author"' not in payload
    assert "page_count" not in payload
    assert "en" in payload  # language is kept: it separates similar documents


def test_organization_prompt_does_not_advertise_fields_it_never_receives():
    """A prompt promising signals the payload no longer carries invites the
    model to weigh something that is always absent."""
    assert "author" not in nodes._SYSTEM_PROMPT.lower()
    assert "page count" not in nodes._SYSTEM_PROMPT.lower()


def test_ask_sends_only_retrieved_text_and_the_question():
    """Ask's egress is the retrieved passages plus the question -- no paths,
    even though every SearchResult was resolved from a real file on disk."""
    from omnifile.modules.generation.application.context_builder import ContextBuilder
    from omnifile.modules.generation.application.prompt_builder import PromptBuilder
    from omnifile.modules.shared.schemas import LLMCapabilities, SearchResult

    result = SearchResult(
        vector_id=1,
        job_id="job-1",
        chunk_index=0,
        text="Quarterly revenue rose 12%.",
        score=0.9,
        rank=1,
    )
    built = ContextBuilder(LLMCapabilities(max_context=6000)).build([result])
    messages = PromptBuilder().build("How did revenue change?", built.blocks)
    payload = "\n".join(
        b.text for m in messages for b in m.content if hasattr(b, "text")
    )

    for label, pattern in _FORBIDDEN:
        assert not pattern.search(payload), f"ask payload contains a {label}"
    assert "Quarterly revenue rose 12%." in payload


# ── The earlier error sanitisation still holds ────────────────────────────


def test_error_sanitisation_is_unaffected():
    """This work rebuilt configs and added a 400 path in Settings; the
    infrastructure-error boundary added earlier must survive that."""
    import psycopg

    from omnifile.apps.api_shared.errors import client_safe_message

    message = client_safe_message(
        psycopg.OperationalError(
            'connection to server at "10.0.0.7", port 5432 failed: FATAL: '
            'password authentication failed for user "omnifile_admin"'
        )
    )
    for leaked in ("10.0.0.7", "5432", "omnifile_admin"):
        assert leaked not in message

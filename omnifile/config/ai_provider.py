"""One place that decides where AI calls go.

OmniFile has three independent AI paths -- Ask (retrieved chunk text), image
indexing (the image bytes themselves), and Organization (filenames and
summaries). Each was constructing its own config, so "provider" only ever
steered Ask: selecting Ollama rebuilt the answering service and left the vision
client and the organization agent pointed at Groq. A user who chose local
processing still shipped every image and every filename to a hosted API.

The fix is not more checks scattered per call site, it is a single resolution
point. ``configs_for()`` returns the config for every AI path at once, so a path
that forgets to ask is a visible omission rather than a silent default to
hosted.

``verify_local_only()`` states the security property as an assertion rather than
a comment, and is what the tests exercise.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from omnifile.config.generation import GenerationConfig
from omnifile.config.image_analysis import ImageAnalysisConfig

Provider = Literal["groq", "ollama"]

# Hostnames that cannot leave the machine. A deliberately closed list: anything
# unrecognised is treated as remote, so a typo or a new endpoint fails toward
# "this is external" rather than quietly claiming to be local.
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0", ""})


def is_local_endpoint(base_url: str | None) -> bool:
    """True only when ``base_url`` resolves to this machine."""
    if not base_url:
        return False
    host = (urlparse(base_url).hostname or "").lower()
    return host in _LOCAL_HOSTS


@dataclass(frozen=True)
class AIConfigs:
    """Every AI path's config, resolved together from one provider choice.

    Grouped in a single object on purpose: adding a fourth AI path means adding
    a field here, which makes the omission impossible to miss at the call sites
    that unpack it.
    """

    provider: Provider
    generation: GenerationConfig
    image_analysis: ImageAnalysisConfig

    def endpoints(self) -> dict[str, str]:
        """path name -> base_url, for verification and for the Settings UI."""
        return {
            "ask": self.generation.base_url,
            "image_analysis": self.image_analysis.base_url,
            # Organization reuses the generation config; named separately
            # because it is a distinct egress path from the user's point of
            # view (it sends filenames, not question text).
            "organization": self.generation.base_url,
        }

    def external_endpoints(self) -> dict[str, str]:
        return {n: u for n, u in self.endpoints().items() if not is_local_endpoint(u)}


def configs_for(
    provider: Provider,
    *,
    generation: GenerationConfig | None = None,
    image_analysis: ImageAnalysisConfig | None = None,
) -> AIConfigs:
    """Build the config for every AI path from one provider choice.

    Explicit overrides are honoured (Settings edits a model name without
    changing provider), but they are verified below rather than trusted -- an
    override is exactly how a hosted URL would slip into local mode.
    """
    if provider == "ollama":
        resolved = AIConfigs(
            provider=provider,
            generation=generation or GenerationConfig.for_ollama(),
            image_analysis=image_analysis or ImageAnalysisConfig.for_ollama(),
        )
        verify_local_only(resolved)
        return resolved

    return AIConfigs(
        provider=provider,
        generation=generation or GenerationConfig(),
        image_analysis=image_analysis or ImageAnalysisConfig(),
    )


class ExternalEgressInLocalMode(RuntimeError):
    """Local mode was configured with an endpoint that leaves the machine."""


def verify_local_only(configs: AIConfigs) -> None:
    """Fail loudly rather than send document content off-machine.

    The Settings screen promises "AI processing stays on this machine" in local
    mode. That promise is only worth making if something enforces it, and an
    exception at configuration time is far better than discovering the leak in
    a provider's request log afterwards.
    """
    external = configs.external_endpoints()
    if external:
        detail = ", ".join(f"{name}={url}" for name, url in sorted(external.items()))
        raise ExternalEgressInLocalMode(
            f"Local (Ollama) mode requires every AI path to be local, but {detail}. "
            "Refusing to send document content to an external provider."
        )

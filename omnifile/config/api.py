"""API request limits -- the ceilings on one request's cost.

Every value here bounds work that is paid for in tokens, wall-clock, or
concurrent load on a provider. They are deliberately generous for real use and
still finite: the point is not to stop a demanding question, it is to stop a
single request (or a flood of them) from scheduling unbounded inference.

Module-level constants rather than a dataclass because ``api_shared/wire.py``
needs them at class-definition time for pydantic ``Field`` constraints, which
is what makes an oversized request fail validation *before* retrieval or any
LLM call rather than after.
"""
from __future__ import annotations

# ── One request's input ───────────────────────────────────────────────────

# ~1000 tokens. Long enough for a pasted paragraph of context, far short of a
# pasted document -- the question is interpolated into the prompt verbatim and,
# unlike retrieved passages, was never subject to the context budget.
MAX_QUESTION_CHARS = 4_000

# Retrieval already clamps to RetrievalConfig.max_top_k (100); this rejects the
# absurd value at the edge instead of silently accepting and quietly ignoring
# it, and keeps the context builder from being handed 10_000 candidates.
MAX_TOP_K = 50

# ── Settings the user can change at runtime ───────────────────────────────
# Unbounded before this: nothing stopped maxTokens=1_000_000, which is a single
# request costing as much as a thousand normal ones.

MAX_OUTPUT_TOKENS = 8_192
MIN_CONTEXT_TOKENS = 256
MAX_CONTEXT_TOKENS = 32_000
MAX_TEMPERATURE = 2.0

# ── Concurrent inference ──────────────────────────────────────────────────
# Desktop is one user on one machine, so these are small on purpose. They cap
# how much inference a burst of requests can have in flight at once; they are
# not a rate limit and do not track usage over time.

MAX_CONCURRENT_ASK = 2
MAX_CONCURRENT_ORGANIZE = 1

# What a rejected caller is told to wait. Advisory only -- a slot frees when
# the work in front of it finishes, not on a timer.
RETRY_AFTER_SECONDS = 5

# ── Expensive work inside one indexing run ────────────────────────────────

# A run's ceiling on vision-model calls. One document can carry thousands of
# embedded images and every one was scheduled for its own VLM call, so a single
# folder could queue effectively unlimited paid inference. Reached -> stop
# scheduling and say so; the text of every document is still indexed.
MAX_VLM_CALLS_PER_RUN = 500

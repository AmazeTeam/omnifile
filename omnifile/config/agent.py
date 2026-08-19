"""Folder-organization agent runtime configuration."""
from __future__ import annotations

from dataclasses import dataclass, field

from omnifile.config.organization_taxonomy import CanonicalTaxonomy, default_taxonomy

# File extensions the agent treats as images when profiling/grouping.
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff", ".svg"})

# Directories a recursive scan never descends into. Without this, organizing a
# folder that happens to contain a checked-out repository or an installed
# node_modules offers to reorganize tens of thousands of source files -- which
# is not what "organize my documents" means, and would blow the file budget
# long before reaching the documents.
_EXCLUDED_DIRS = frozenset({
    ".git", ".svn", ".hg", "node_modules", "__pycache__", ".venv", "venv",
    "env", ".idea", ".vscode", "dist", "build", "target", ".next", ".cache",
    "site-packages", "$RECYCLE.BIN", "System Volume Information",
})


@dataclass
class ProviderLimits:
    """What the configured model/provider will actually accept.

    Deliberately not Groq-specific and deliberately not inferred from the model
    name: every field is a number a deployment can set for whatever it is
    pointed at, including a local Ollama server with no limits worth speaking
    of. The defaults are conservative enough to work on a free hosted tier,
    which is the configuration most likely to be hit first and the one that
    previously failed hardest.

    Two independent ceilings matter, and conflating them is what broke before:

    - ``max_request_tokens`` bounds ONE request (prompt + reserved output).
      Exceeding it is an immediate rejection -- HTTP 413 on Groq -- before the
      model sees anything.
    - ``tokens_per_minute`` bounds the SUM across requests in a rolling minute.
      Exceeding it is a 429, and it is why issuing batches back to back at full
      speed fails even when every individual request is legal.
    """

    # Reserved output budget per classification request. The measured failure
    # this replaces: the default 1024 was consumed entirely by a reasoning
    # model's chain-of-thought before it emitted any JSON, so EVERY batch
    # truncated -- including a 19-file one -- and the whole run silently fell
    # back to grouping by file extension. 4096 was the measured point at which
    # 60-file batches completed; 4000 is that, rounded, and truncation is now
    # detected and answered by splitting rather than by losing the batch.
    max_output_tokens: int = 4000

    # Total tokens permitted in ONE request. Comfortably inside every model this
    # ships against (all have >= 32k context) while leaving real room for files.
    # A tier that rejects requests smaller than this -- Groq's free tier counts
    # a single request against its per-minute allowance and returns 413 -- does
    # not need this lowered: the oversized-request path splits the batch and
    # retries automatically, so the run self-corrects rather than failing.
    max_request_tokens: int = 12000

    # Rolling per-minute allowances. None means "do not pace", which is correct
    # for a local model and for paid tiers where the limit is far above what one
    # organize run consumes. A constrained hosted tier should set these: pacing
    # is cheaper than discovering the limit through 429s and backoff.
    tokens_per_minute: int | None = None
    requests_per_minute: int | None = None

    # Application-level retry. Separate from, and deliberately not reliant on,
    # the OpenAI SDK's own max_retries (2 by default): the SDK does not retry
    # 413 at all, gives no visibility into what it retried, and cannot know
    # that the correct response to an oversized request here is to SPLIT it.
    max_retries: int = 3
    backoff_base_seconds: float = 2.0
    backoff_max_seconds: float = 45.0

    # Characters per token, for the pre-flight size estimate. Deliberately a
    # cheap heuristic rather than a real tokenizer: tiktoken does not cover
    # non-OpenAI models, and being approximately right costs one extra split
    # while being precisely right would cost a dependency and a download.
    # 3.5 under-estimates characters per token slightly, so the estimate errs
    # toward splitting early rather than sending something too large.
    chars_per_token: float = 3.5
    # Extra head-room applied to every estimate.
    safety_margin: float = 0.20

    @classmethod
    def for_local(cls) -> "ProviderLimits":
        """A self-hosted model: no vendor quota, so a bigger budget."""
        return cls(max_output_tokens=8000, max_request_tokens=32000)

    @classmethod
    def for_constrained_tier(
        cls, tokens_per_minute: int = 8000, requests_per_minute: int = 30
    ) -> "ProviderLimits":
        """A rate-limited hosted tier (e.g. a free plan).

        Sized so one request fits inside the per-minute allowance on its own,
        and paced so consecutive requests do not exhaust it. Without pacing the
        run still completes -- 429s are retried with backoff -- but it spends
        minutes waiting instead of seconds not being rejected.
        """
        return cls(
            max_output_tokens=3000,
            max_request_tokens=min(7000, tokens_per_minute),
            tokens_per_minute=tokens_per_minute,
            requests_per_minute=requests_per_minute,
        )


@dataclass
class AgentConfig:
    """Tunables for the organization agent; never changes what it decides."""

    # Cap the files considered in one run so the profile/propose steps stay
    # bounded.
    max_files: int = 2000

    # Scan subfolders? A hierarchical taxonomy over only the top level of a
    # folder is a contradiction, and the freeze rule (plan_moves) is what makes
    # descending safe: files already correctly filed stay put.
    recursive: bool = True

    # How deep the *proposed* taxonomy may go ("AI/Computer Vision/YOLO" = 3).
    max_depth: int = 3

    # How deep the scan itself descends.
    max_scan_depth: int = 12

    # Upper bound on files per LLM request. This is now a CEILING, not the
    # batch size: the real size is computed per batch from the estimated token
    # cost of those specific files (see application/batching.py), because file
    # entries vary enormously in size once summaries are included.
    batch_size: int = 60
    # Never go below this when splitting, or a pathological file could drive
    # the batch size to 1 and issue one request per file.
    min_batch_size: int = 5

    # A category holding fewer than this many files is folded into its parent
    # rather than becoming a directory.
    min_folder_size: int = 2

    # Confidence levels below this are surfaced as "needs review" and left in
    # place instead of being moved. NOTE: this is the model's SELF-REPORTED
    # confidence and is not calibrated -- measured against ground truth it
    # showed no usable correlation with correctness. It is retained as a weak
    # signal and as the model's own way of declining, never as a probability.
    min_move_confidence: str = "medium"

    # How much content the classifier is shown per file. The summary alone is
    # the first ~500 characters of the document, so a file whose subject is
    # established after its opening paragraph was previously invisible. Chunks
    # are pulled from the EXISTING index (no re-extraction) to widen that
    # window under a hard character cap, so the representation gets more
    # relevant, not merely longer.
    content_chars_per_file: int = 900
    chunks_per_file: int = 3

    image_extensions: frozenset[str] = field(default_factory=lambda: _IMAGE_EXTS)
    excluded_dirs: frozenset[str] = field(default_factory=lambda: _EXCLUDED_DIRS)
    provider_limits: ProviderLimits = field(default_factory=ProviderLimits)
    taxonomy: CanonicalTaxonomy = field(default_factory=default_taxonomy)

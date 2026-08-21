"""Regression tests for the production-hardening pass.

Each test pins a failure that was observed against a real provider, not a
hypothetical one. They are permanent product tests, not benchmark leftovers:
every one of them would have caught a defect that reached a user.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from omnifile.config.agent import AgentConfig, ProviderLimits
from omnifile.config.organization_taxonomy import (
    CanonicalTaxonomy,
    emergent_taxonomy,
)
from omnifile.modules.agentic.application import nodes
from omnifile.modules.agentic.application.batching import (
    compute_budget,
    estimate_tokens,
    plan_batches,
    split_batch,
)
from omnifile.modules.agentic.application.deps import AgentDeps
from omnifile.modules.agentic.application.llm_policy import (
    CallMetrics,
    Outcome,
    RateLimiter,
    classify_error,
    retry_after_seconds,
    run_batch,
)
from omnifile.modules.agentic.domain.entities import FileProfile, Move, SchemeFolder
from omnifile.modules.agentic.domain.taxonomy import canonicalise, is_generic
from omnifile.modules.agentic.infrastructure.in_memory_file_ops import InMemoryFileOps
from omnifile.modules.shared.schemas import Answer


def _deps(config=None, llm_client=None, chunk_store=None) -> AgentDeps:
    return AgentDeps(
        config=config or AgentConfig(),
        file_ops=InMemoryFileOps(),
        llm_client=llm_client,
        chunk_store=chunk_store,
    )


def _profiles(n: int, summary: str = "A quarterly financial report and budget.") -> list:
    return [
        FileProfile(path=Path(f"/f/file{i}.pdf"), name=f"file{i}.pdf", extension=".pdf",
                    size_bytes=10, indexed=True, job_id=f"job{i}", summary=summary)
        for i in range(n)
    ]


# ── Provider error classification ──────────────────────────────────────────


class _StatusError(Exception):
    def __init__(self, status, message=""):
        super().__init__(message)
        self.status_code = status


@pytest.mark.parametrize("status,message,expected", [
    (413, "Request too large for model", Outcome.TOO_LARGE),
    (429, "rate limit exceeded", Outcome.RATE_LIMITED),
    (500, "internal server error", Outcome.ERROR),
    (503, "service unavailable", Outcome.ERROR),
    (None, "Read timed out", Outcome.ERROR),
    (None, "connection reset", Outcome.ERROR),
])
def test_provider_errors_are_classified(status, message, expected):
    """Matched on status/text rather than SDK exception classes, so the policy
    survives a provider or SDK change."""
    assert classify_error(_StatusError(status, message)) == expected


def test_413_is_classified_from_message_without_a_status_code():
    """Some clients surface the body but not the status."""
    assert classify_error(RuntimeError(
        "Error code: 413 - please reduce your message size and try again"
    )) == Outcome.TOO_LARGE


def test_retry_after_header_is_honoured():
    class _Response:
        headers = {"retry-after": "7"}

    exc = _StatusError(429)
    exc.response = _Response()
    assert retry_after_seconds(exc, 0, ProviderLimits()) == 7.0


def test_backoff_grows_and_is_capped():
    limits = ProviderLimits(backoff_base_seconds=2, backoff_max_seconds=10)
    early = retry_after_seconds(RuntimeError("x"), 0, limits)
    late = retry_after_seconds(RuntimeError("x"), 8, limits)
    assert early < late
    assert late <= 10 * 1.25  # cap, plus the jitter band


# ── Retry / split policy ───────────────────────────────────────────────────


def test_rate_limited_batch_is_retried_not_dropped():
    """KeyRotator is round-robin load spreading, NOT retry. Before this policy
    existed a 429 lost the batch and its files with it."""
    attempts = {"n": 0}

    def send(items):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise _StatusError(429, "rate limit exceeded")
        return ("parsed", Outcome.OK)

    metrics = CallMetrics()
    results = run_batch([1, 2, 3], send=send, limits=ProviderLimits(max_retries=3),
                        metrics=metrics, sleep=lambda _s: None)
    assert len(results) == 1 and results[0].ok
    assert metrics.retries == 1 and metrics.rate_limited == 1


def test_oversized_request_is_split_and_every_file_survives():
    """The measured 413: a 60-file batch exceeded the provider ceiling. It must
    split, not disappear."""
    def send(items):
        if len(items) > 2:
            raise _StatusError(413, "Request too large")
        return (f"ok:{len(items)}", Outcome.OK)

    metrics = CallMetrics()
    batch = list(range(8))
    results = run_batch(batch, send=send, limits=ProviderLimits(),
                        metrics=metrics, sleep=lambda _s: None)
    assert all(r.ok for r in results)
    recovered = [item for r in results for item in r.items]
    assert sorted(recovered) == batch          # nothing lost
    assert metrics.splits > 0


def test_truncated_reply_splits_rather_than_retrying_the_same_size():
    """Retrying an identical request produces an identical truncation. A
    shorter reply needs fewer files."""
    def send(items):
        if len(items) > 2:
            return (None, Outcome.TRUNCATED)
        return ("ok", Outcome.OK)

    metrics = CallMetrics()
    results = run_batch(list(range(8)), send=send, limits=ProviderLimits(),
                        metrics=metrics, sleep=lambda _s: None)
    assert all(r.ok for r in results)
    assert metrics.truncated > 0 and metrics.splits > 0


def test_exhausted_retries_return_the_items_for_accounting():
    """A terminal failure must still hand back its files so the caller can
    record them. Returning nothing is how files silently vanished."""
    def send(items):
        raise _StatusError(500, "boom")

    metrics = CallMetrics()
    results = run_batch([1, 2], send=send, limits=ProviderLimits(max_retries=1),
                        metrics=metrics, sleep=lambda _s: None)
    assert len(results) == 1
    assert not results[0].ok
    assert results[0].items == [1, 2]
    assert metrics.failed_batches == 1


def test_unsplittable_oversized_batch_is_terminal_but_accounted():
    def send(items):
        raise _StatusError(413, "too large")

    metrics = CallMetrics()
    results = run_batch([42], send=send, limits=ProviderLimits(),
                        metrics=metrics, sleep=lambda _s: None)
    assert results[0].items == [42] and not results[0].ok


def test_malformed_reply_is_retried_once_then_abandoned():
    calls = {"n": 0}

    def send(items):
        calls["n"] += 1
        return (None, Outcome.MALFORMED)

    metrics = CallMetrics()
    results = run_batch([1], send=send, limits=ProviderLimits(max_retries=3),
                        metrics=metrics, sleep=lambda _s: None)
    assert not results[0].ok
    assert calls["n"] == 2, "a bad parse deserves one more sample, not four"


def test_rate_limiter_paces_to_stay_inside_the_allowance():
    slept: list[float] = []
    limits = ProviderLimits(tokens_per_minute=1000, requests_per_minute=None)
    limiter = RateLimiter(limits, sleep=slept.append)
    limiter.acquire(600)
    limiter.acquire(600)          # would exceed 1000 in the same window
    assert slept, "second call should have waited"


def test_rate_limiter_is_disabled_when_unconfigured():
    slept: list[float] = []
    limiter = RateLimiter(ProviderLimits(tokens_per_minute=None, requests_per_minute=None),
                          sleep=slept.append)
    for _ in range(50):
        limiter.acquire(10_000)
    assert slept == []


# ── Token-aware batching ───────────────────────────────────────────────────


def test_batches_are_sized_by_tokens_not_only_by_count():
    limits = ProviderLimits()
    budget = compute_budget(limits, overhead_tokens=100)
    heavy = [{"id": i, "content": "x" * 4000} for i in range(20)]
    batches = plan_batches(heavy, cost=lambda e: estimate_tokens(e["content"], limits),
                           budget=budget, max_items=60, min_items=1)
    assert len(batches) > 1, "token cost must be able to close a batch before max_items"
    assert sum(len(b) for b in batches) == 20


def test_batching_respects_the_item_ceiling():
    budget = compute_budget(ProviderLimits.for_local(), overhead_tokens=10)
    items = [{"id": i} for i in range(100)]
    batches = plan_batches(items, cost=lambda e: 1, budget=budget, max_items=25, min_items=5)
    assert max(len(b) for b in batches) <= 25
    assert sum(len(b) for b in batches) == 100


def test_a_single_oversized_item_still_gets_a_batch():
    """Dropping it would be silent data loss; sending it fails visibly and is
    then handled by the retry policy."""
    budget = compute_budget(ProviderLimits(), overhead_tokens=10)
    batches = plan_batches([{"id": 0, "big": "x" * 500_000}],
                           cost=lambda e: 10 ** 6, budget=budget,
                           max_items=60, min_items=5)
    assert sum(len(b) for b in batches) == 1


def test_min_batch_size_stops_one_large_file_fragmenting_the_run():
    budget = compute_budget(ProviderLimits(), overhead_tokens=10)
    items = [{"id": i} for i in range(30)]
    batches = plan_batches(items, cost=lambda e: 10 ** 5, budget=budget,
                           max_items=60, min_items=10)
    assert all(len(b) >= 10 or b is batches[-1] for b in batches)


def test_split_batch_halves_and_preserves_everything():
    halves = split_batch(list(range(9)))
    assert sorted(x for h in halves for x in h) == list(range(9))
    assert split_batch([1]) == [[1]], "a single item cannot be split"


# ── Canonical taxonomy ─────────────────────────────────────────────────────


def test_abbreviations_resolve_through_the_alias_table():
    """Stemming provably cannot connect 'CV' to 'Computer Vision'; only an
    explicit alias can. This was a measured limitation."""
    tax = CanonicalTaxonomy()
    assert canonicalise("CV", tax)[0] == "Engineering/Computer Vision"
    assert canonicalise("LLM", tax)[0] == "Engineering/Large Language Models"
    assert canonicalise("NLP", tax)[0] == "Engineering/Natural Language Processing"


def test_synonym_categories_collapse_to_one_canonical_folder():
    """The measured instability: HR/Recruiting on one run, HR/Recruitment on
    the next; Legal/Contracts vs Legal/Agreements."""
    tax = CanonicalTaxonomy()
    assert canonicalise("HR/Recruiting", tax)[0] == canonicalise("HR/Recruitment", tax)[0]
    assert canonicalise("Legal/Agreements", tax)[0] == canonicalise("Legal/Contracts", tax)[0]


def test_exact_and_case_variants_map_to_the_same_category():
    tax = CanonicalTaxonomy()
    for variant in ("Finance/Invoices", "finance/invoices", "Finance / Invoice"):
        assert canonicalise(variant, tax)[0] == "Finance/Invoices"


def test_a_shared_parent_alone_is_not_a_category_match():
    """Found in live use: "Personal/Illustrations" resolved to
    "Personal/Identity Documents".

    The fuzzy score was computed against the shorter side, so the single shared
    word "Personal" reached the threshold on its own. A category's identity is
    its LEAF -- the parent is context -- and for a folder like Identity
    Documents the cost of a wrong match is not symmetric with the benefit.
    """
    tax = CanonicalTaxonomy()
    for proposed in ("Personal/Random Junk", "Legal/Something Odd",
                     "Finance/Nonsense Category"):
        name, how = canonicalise(proposed, tax)
        assert how == "fallback", f"{proposed} matched {name} on its parent alone"
        assert name == tax.fallback_category


@pytest.mark.parametrize("proposed", [
    "Illustrations", "Artwork", "Drawings", "Personal/Illustrations",
    # The photo vocabulary must keep resolving too: the category is no longer
    # literally named "Photos", so without an alias the commonest word for it
    # would be the one that stopped working.
    "Photos", "Personal/Photos", "Pictures", "Images",
])
def test_image_vocabulary_resolves_instead_of_falling_back(proposed):
    """The VLM describes standalone images as "an anime-style illustration
    of...", so the model proposes categories in that vocabulary. Without these
    aliases, real personal images were sent to the fallback -- correct
    behaviour given an incomplete taxonomy, but the taxonomy was the gap."""
    name, how = canonicalise(proposed, CanonicalTaxonomy())
    assert name == "Personal/Images & Artwork" and how == "alias"


def test_no_alias_points_at_a_category_that_does_not_exist():
    """A rename that misses an alias turns it into a silent fallback: the
    proposal resolves to a path outside `categories`, matches nothing, and the
    file is quietly left unfiled. Cheap to assert, easy to break."""
    tax = CanonicalTaxonomy()
    dangling = {k: v for k, v in tax.aliases.items() if v not in tax.categories}
    assert not dangling, f"aliases point at non-existent categories: {dangling}"


def test_an_unrecognised_category_goes_to_the_fallback_not_the_nearest_guess():
    """Filing a document confidently in the wrong place is worse than filing it
    somewhere honestly named."""
    tax = CanonicalTaxonomy()
    name, how = canonicalise("Underwater Basket Weaving", tax)
    assert name == tax.fallback_category and how == "fallback"


def test_empty_taxonomy_restores_emergent_naming():
    """Adopting the canonical layer must be a data decision, not a code one."""
    name, how = canonicalise("Whatever The Model Said", emergent_taxonomy())
    assert name == "Whatever The Model Said" and how == "passthrough"


@pytest.mark.parametrize("name", [
    "Misc", "Other", "Unsorted", "Uncategorized", "Review", "unknown",
    "Work/Misc", "Documents",
])
def test_generic_dump_folder_names_are_detected(name):
    from omnifile.config.organization_taxonomy import GENERIC_NAMES

    assert is_generic(name, GENERIC_NAMES)


@pytest.mark.parametrize("name", ["Finance/Invoices", "Engineering", "Legal/NDAs"])
def test_real_categories_are_not_mistaken_for_dump_folders(name):
    from omnifile.config.organization_taxonomy import GENERIC_NAMES

    assert not is_generic(name, GENERIC_NAMES)


def test_shape_taxonomy_routes_generic_names_to_the_fallback():
    deps = _deps()
    shaped = nodes._shape_taxonomy(deps, [
        SchemeFolder("Unsorted", "", [Path("/f/a.pdf"), Path("/f/b.pdf")], confidence="high"),
    ])
    assert shaped[0].name == deps.config.taxonomy.fallback_category


def test_shape_taxonomy_is_deterministic_for_the_same_input():
    """Same corpus in, same plan out -- ordering included."""
    deps = _deps()
    def folders():
        # Fresh objects each call: _shape_taxonomy mutates what it is given.
        return [
            SchemeFolder("Finance/Invoices", "",
                         [Path("/f/b.pdf"), Path("/f/a.pdf")], confidence="high"),
            SchemeFolder("HR/Recruiting", "",
                         [Path("/f/d.pdf"), Path("/f/c.pdf")], confidence="high"),
        ]
    first = nodes._shape_taxonomy(deps, folders())
    second = nodes._shape_taxonomy(deps, folders())
    assert [(f.name, [str(p) for p in f.file_paths]) for f in first] == \
           [(f.name, [str(p) for p in f.file_paths]) for f in second]


def test_canonical_categories_are_not_folded_away_when_small():
    """A category a human put in the taxonomy exists because they decided it
    should, so it survives the undersized-leaf rule."""
    deps = _deps(AgentConfig(min_folder_size=5))
    shaped = nodes._shape_taxonomy(deps, [
        SchemeFolder("Finance/Invoices", "", [Path("/f/a.pdf")], confidence="high"),
    ])
    assert shaped[0].name == "Finance/Invoices"


# ── Content representation ─────────────────────────────────────────────────


class _FakeChunk:
    def __init__(self, text):
        self.text = text


class _FakeChunkStore:
    def __init__(self, by_job):
        self._by_job = by_job

    def get_by_job_id(self, job_id):
        return self._by_job.get(job_id, [])


def test_content_excerpt_widens_the_window_using_existing_chunks():
    """The measured defect: a document at 260 and 54,000 characters produced
    identical predictions, because only the ~300-char summary was ever seen."""
    profile = _profiles(1, summary="Opening paragraph about budgets.")[0]
    store = _FakeChunkStore({"job0": [
        _FakeChunk("Opening paragraph about budgets."),          # duplicate of summary
        _FakeChunk("Later section covering vendor contract renewal terms."),
    ]})
    deps = _deps(chunk_store=store)
    excerpt = nodes._content_excerpt(profile, deps)
    assert "vendor contract renewal" in excerpt
    assert excerpt.count("Opening paragraph") == 1, "summary and first chunk overlap"


def test_content_excerpt_is_bounded():
    profile = _profiles(1, summary="x" * 50_000)[0]
    deps = _deps(AgentConfig(content_chars_per_file=500))
    assert len(nodes._content_excerpt(profile, deps)) <= 500


def test_content_excerpt_degrades_to_summary_without_a_chunk_store():
    profile = _profiles(1, summary="Just the summary.")[0]
    assert nodes._content_excerpt(profile, _deps()) == "Just the summary."


def test_the_widened_content_field_does_not_reintroduce_path_disclosure():
    """The excerpt is new prompt surface, so it gets its own leak test.

    Widening what the classifier sees must not undo the decision that absolute
    paths never leave the machine (see test_prompt_leakage.py). Chunk text is
    document content the user chose to index; the file's location is not.
    """
    profile = FileProfile(
        path=Path(r"C:\Users\jane.doe\Private\salary 2026.pdf"),
        name="salary 2026.pdf", extension=".pdf", size_bytes=1,
        indexed=True, job_id="job0", summary="Compensation review notes.",
        parent_folder="Private",
    )
    store = _FakeChunkStore({"job0": [_FakeChunk("Annual compensation banding.")]})
    entry = nodes._listing_entry(0, profile, _deps(chunk_store=store))
    blob = json.dumps(entry)
    assert "jane.doe" not in blob
    assert "C:\\\\Users" not in blob and "C:/Users" not in blob
    assert "path" not in entry


def test_content_excerpt_survives_a_failing_chunk_store():
    class _Broken:
        def get_by_job_id(self, job_id):
            raise RuntimeError("db down")

    profile = _profiles(1, summary="Summary survives.")[0]
    assert nodes._content_excerpt(profile, _deps(chunk_store=_Broken())) == "Summary survives."


# ── File completeness ──────────────────────────────────────────────────────


def test_undo_removes_every_level_it_created(tmp_path):
    """Undo must restore the LAYOUT, not just the files.

    Found in live use: undoing a move into "HR/Employee Records" removed that
    folder but left "HR" standing empty. The cleanup only ever considered the
    file's immediate parent, which was complete when the taxonomy was flat and
    silently incomplete the moment it gained a second level.
    """
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.agentic.application.factory import (
        DISABLED,
        build_organization_agent,
    )
    from omnifile.modules.agentic.domain.entities import ApprovalDecision, ExecutionReport

    src = tmp_path / "report.pdf"
    src.write_text("Employee record for a fictional person.", encoding="utf-8")
    pre_existing = tmp_path / "Keep Me"
    pre_existing.mkdir()
    (pre_existing / "untouched.txt").write_text("x", encoding="utf-8")

    agent = build_organization_agent(
        WorkerConfig(metadata_database_url=None),
        AgentConfig(),
        llm_client=DISABLED, metadata_db=DISABLED,
        chunk_store=DISABLED, history=DISABLED,
    )
    # Drive execution directly with a nested destination, so the test pins the
    # cleanup rather than whatever a model happens to propose.
    deps = agent._deps
    dst = tmp_path / "HR" / "Employee Records" / "report.pdf"
    moves = [Move(src=src, dst=dst, reason="test", job_id=None,
                  category="HR/Employee Records", confidence="high")]
    out = nodes.execute_moves(deps)({
        "folder_path": str(tmp_path), "moves": moves,
        "discovered_files": [str(src)],
    })
    assert dst.exists(), "precondition: the move must have happened"

    agent.undo(ExecutionReport(undo_journal=out["undo_journal"]))

    assert src.exists(), "the file must be back"
    assert not (tmp_path / "HR" / "Employee Records").exists()
    assert not (tmp_path / "HR").exists(), "the parent level must go too"
    # A folder organization did not create is never touched.
    assert (pre_existing / "untouched.txt").exists()


def test_undo_leaves_a_folder_that_still_holds_something(tmp_path):
    """The cleanup walks up levels, so it must still stop at anything occupied."""
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.agentic.application.factory import (
        DISABLED,
        build_organization_agent,
    )
    from omnifile.modules.agentic.domain.entities import ApprovalDecision, ExecutionReport

    src = tmp_path / "a.pdf"
    src.write_text("x", encoding="utf-8")
    agent = build_organization_agent(
        WorkerConfig(metadata_database_url=None), AgentConfig(),
        llm_client=DISABLED, metadata_db=DISABLED,
        chunk_store=DISABLED, history=DISABLED,
    )
    dst = tmp_path / "HR" / "Employee Records" / "a.pdf"
    out = nodes.execute_moves(agent._deps)({
        "folder_path": str(tmp_path),
        "moves": [Move(src=src, dst=dst, reason="t", job_id=None, confidence="high")],
        "discovered_files": [str(src)],
    })
    # The user drops something into the parent after the move.
    (tmp_path / "HR" / "mine.txt").write_text("mine", encoding="utf-8")

    agent.undo(ExecutionReport(undo_journal=out["undo_journal"]))

    assert not (tmp_path / "HR" / "Employee Records").exists(), "empty level goes"
    assert (tmp_path / "HR" / "mine.txt").exists(), "occupied level stays, with its contents"


def test_every_scanned_file_reaches_a_terminal_state(tmp_path):
    """input == moved + skipped/review + failed. A file that reaches none of
    them has silently disappeared, which is the defect this guarantees against."""
    files = [tmp_path / f"f{i}.pdf" for i in range(5)]
    profiles = [FileProfile(path=f, name=f.name, extension=".pdf", size_bytes=1,
                            indexed=False) for f in files]
    # The scheme covers only two of the five files.
    scheme = [SchemeFolder("Finance/Invoices", "", files[:2], confidence="high")]
    out = nodes.plan_moves(_deps())({
        "folder_path": str(tmp_path), "scheme": scheme,
        "file_profiles": profiles, "discovered_files": [str(f) for f in files],
    })
    accounted = {m.src for m in out["moves"]} | {m.src for m in out["review"]}
    assert accounted == set(files)
    assert any("could not be accounted for" in w for w in out["warnings"])


def test_files_the_model_omitted_are_reported_not_dropped():
    """One measured run omitted 20 of 79 files from its reply entirely."""
    profiles = _profiles(4)

    class PartialLLM:
        def generate(self, messages):
            payload = json.loads(messages[-1].content[0].text)
            first = payload["files"][0]["id"]
            return Answer(text=json.dumps({"folders": [
                {"name": "Finance/Invoices", "rationale": "x", "confidence": "high",
                 "files": [first]},
            ]}), citations=[])

    out = nodes.propose_scheme(_deps(llm_client=PartialLLM()))({"file_profiles": profiles})
    placed = {str(p) for f in out["scheme"] for p in f.file_paths}
    assert placed == {str(p.path) for p in profiles}, "omitted files must still appear"
    unclassified = [f for f in out["scheme"] if f.confidence == "unknown"]
    assert unclassified, "omitted files belong in the fallback at unknown confidence"


def test_a_total_llm_failure_still_accounts_for_every_file():
    profiles = _profiles(3)

    class DeadLLM:
        def generate(self, messages):
            raise _StatusError(500, "provider down")

    out = nodes.propose_scheme(_deps(llm_client=DeadLLM()))({"file_profiles": profiles})
    placed = {str(p) for f in out["scheme"] for p in f.file_paths}
    assert placed == {str(p.path) for p in profiles}


# ── Observability ──────────────────────────────────────────────────────────


def test_metrics_are_reported_and_carry_no_content():
    profiles = _profiles(3)

    class LLM:
        def generate(self, messages):
            payload = json.loads(messages[-1].content[0].text)
            return Answer(text=json.dumps({"folders": [
                {"name": "Finance/Invoices", "rationale": "x", "confidence": "high",
                 "files": [f["id"] for f in payload["files"]]},
            ]}), citations=[], prompt_tokens=123, completion_tokens=45)

    out = nodes.propose_scheme(_deps(llm_client=LLM()))({"file_profiles": profiles})
    metrics = out["llm_metrics"]
    assert metrics["llmCalls"] >= 1
    assert set(metrics) >= {"llmCalls", "retries", "batchSplits", "failedBatches"}
    blob = json.dumps(metrics)
    assert "file0" not in blob and "financial" not in blob.lower()


# ── Dependency injection semantics ─────────────────────────────────────────


def test_disabled_sentinel_actually_disables_a_dependency():
    """`None` means 'not supplied, build the default'. Before DISABLED existed
    there was no way to say 'explicitly off', so a control condition silently
    became the treatment condition."""
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.agentic.application.factory import (
        DISABLED,
        build_organization_agent,
    )

    agent = build_organization_agent(
        WorkerConfig(metadata_database_url=None),
        metadata_db=DISABLED, llm_client=DISABLED,
        chunk_store=DISABLED, history=DISABLED,
    )
    deps = agent._deps
    assert deps.metadata_db is None
    assert deps.llm_client is None
    assert deps.chunk_store is None
    assert deps.history is None

"""Benchmark domain entities (pure data; no I/O).

A ``BenchmarkQuery`` is what the dataset ships (query text + category + tags,
never a ground-truth answer). A ``RetrievedItem`` is one result the real search
service returned, captured so a run is reproducible and judge-able offline. A
``Judgment`` is the human's Relevant/Not-Relevant label for one (query, chunk)
pair -- the reusable asset that makes the benchmark improve over time.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class QueryCategory(str, Enum):
    """Drives the text / image / hybrid breakdown in the metrics.

    ``STANDALONE_IMAGE`` is supported by the framework but unused by the current
    corpus (it contains no standalone image files); it aggregates under image.
    """

    TEXT = "text"
    IMAGE = "image"
    HYBRID = "hybrid"
    STANDALONE_IMAGE = "standalone_image"

    @classmethod
    def from_value(cls, value: str) -> "QueryCategory":
        try:
            return cls(value)
        except ValueError:
            return cls.TEXT

    @property
    def bucket(self) -> str:
        """The breakdown bucket this category rolls up into."""
        if self is QueryCategory.STANDALONE_IMAGE:
            return QueryCategory.IMAGE.value
        return self.value


class Label(str, Enum):
    """Graded relevance, stored from day one so nDCG can be added without
    re-labeling. Binary metrics use ``is_relevant`` (label >= relevant)."""

    NOT_RELEVANT = "not_relevant"
    RELEVANT = "relevant"
    HIGHLY_RELEVANT = "highly_relevant"

    @classmethod
    def from_value(cls, value: str) -> "Label":
        return cls(value)

    @property
    def gain(self) -> int:
        """Graded gain for future nDCG (0 / 1 / 2)."""
        return {
            Label.NOT_RELEVANT: 0,
            Label.RELEVANT: 1,
            Label.HIGHLY_RELEVANT: 2,
        }[self]

    @property
    def is_relevant(self) -> bool:
        """Binary relevance used by Precision@k / Hit Rate@k / MRR."""
        return self is not Label.NOT_RELEVANT


@dataclass(frozen=True)
class BenchmarkQuery:
    """One benchmark query. ``category``/``tags`` describe the query's intent
    (for the breakdown metrics); they are NOT ground truth about which document
    is correct -- that is what the human evaluator supplies.

    ``source_vector_id`` is set for a GENERATED query: the chunk the question
    was written from. That chunk is the one piece of near-certain ground truth
    available without a human, so it is pre-seeded as a judgment (see
    Judgment.source) -- turning the evaluator's job from "label everything from
    scratch" into "confirm or correct". ``None`` for a hand-written query.
    ``source_path`` is kept alongside purely for display.
    """

    id: str
    query: str
    category: QueryCategory = QueryCategory.TEXT
    tags: list[str] = field(default_factory=list)
    source_vector_id: int | None = None
    source_path: str | None = None
    source_excerpt: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "query": self.query,
            "category": self.category.value,
            "tags": list(self.tags),
            "source_vector_id": self.source_vector_id,
            "source_path": self.source_path,
            "source_excerpt": self.source_excerpt,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "BenchmarkQuery":
        source_vector_id = raw.get("source_vector_id")
        return cls(
            id=str(raw["id"]),
            query=str(raw["query"]),
            category=QueryCategory.from_value(str(raw.get("category", "text"))),
            tags=list(raw.get("tags", [])),
            source_vector_id=int(source_vector_id) if source_vector_id is not None else None,
            source_path=raw.get("source_path"),
            source_excerpt=raw.get("source_excerpt"),
        )


@dataclass
class RetrievedItem:
    """One result the search service returned for a query, at a given rank.

    ``text`` for an image result is the VLM caption + OCR transcription (what
    OmniFile actually indexed for that image). ``source_kind`` ("text"/"image")
    and ``image_index`` (>=0 for image-derived chunks) let the UI badge and
    render image hits distinctly.
    """

    rank: int
    vector_id: int
    job_id: str
    score: float
    text: str
    source_kind: str = "text"
    image_index: int = -1
    page_number: int | None = None
    section_title: str | None = None
    path: str | None = None
    sources: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "rank": self.rank,
            "vector_id": self.vector_id,
            "job_id": self.job_id,
            "score": self.score,
            "text": self.text,
            "source_kind": self.source_kind,
            "image_index": self.image_index,
            "page_number": self.page_number,
            "section_title": self.section_title,
            "path": self.path,
            "sources": list(self.sources),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "RetrievedItem":
        return cls(
            rank=int(raw["rank"]),
            vector_id=int(raw["vector_id"]),
            job_id=str(raw.get("job_id", "")),
            score=float(raw.get("score", 0.0)),
            text=str(raw.get("text", "")),
            source_kind=str(raw.get("source_kind", "text")),
            image_index=int(raw.get("image_index", -1)),
            page_number=raw.get("page_number"),
            section_title=raw.get("section_title"),
            path=raw.get("path"),
            sources=list(raw.get("sources", [])),
        )


@dataclass
class RunResult:
    """The ordered results captured for one query in one retrieval run."""

    query_id: str
    results: list[RetrievedItem] = field(default_factory=list)
    strategy: str = "hybrid"
    top_k: int = 10
    ran_at: str | None = None

    def to_dict(self) -> dict:
        return {
            "query_id": self.query_id,
            "strategy": self.strategy,
            "top_k": self.top_k,
            "ran_at": self.ran_at,
            "results": [r.to_dict() for r in self.results],
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "RunResult":
        return cls(
            query_id=str(raw["query_id"]),
            results=[RetrievedItem.from_dict(r) for r in raw.get("results", [])],
            strategy=str(raw.get("strategy", "hybrid")),
            top_k=int(raw.get("top_k", 10)),
            ran_at=raw.get("ran_at"),
        )


class JudgmentSource(str, Enum):
    """Who produced a label.

    Only ``HUMAN`` is authoritative. The other two are unverified suggestions
    that exist to save labelling effort, and are tracked separately so the UI
    can mark them, the human can override them, and coverage can report how
    much of a score rests on confirmed labels:

    ``GENERATED`` -- the pre-seeded judgment for a generated query's own source
    chunk (high confidence: the question was written from that chunk).
    ``AUTO`` -- an LLM's prediction from Auto Judge (lower confidence: the same
    class of model being evaluated is grading the retrieval).
    """

    HUMAN = "human"
    GENERATED = "generated"
    AUTO = "auto"

    @classmethod
    def from_value(cls, value: str) -> "JudgmentSource":
        try:
            return cls(value)
        except ValueError:
            return cls.HUMAN


@dataclass
class Judgment:
    """A relevance label for one (query, retrieved-chunk) pair.

    Keyed by (dataset_id, query_id, vector_id). ``vector_id`` is OmniFile's
    stable deterministic chunk id, so the label is reused for that chunk across
    re-index and across every future run -- and, because it is independent of
    how the chunk was retrieved, across every retrieval strategy too.
    """

    dataset_id: str
    query_id: str
    vector_id: int
    label: Label
    judged_at: str
    source: JudgmentSource = JudgmentSource.HUMAN

    def to_dict(self) -> dict:
        return {
            "dataset_id": self.dataset_id,
            "query_id": self.query_id,
            "vector_id": self.vector_id,
            "label": self.label.value,
            "judged_at": self.judged_at,
            "source": self.source.value,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "Judgment":
        return cls(
            dataset_id=str(raw["dataset_id"]),
            query_id=str(raw["query_id"]),
            vector_id=int(raw["vector_id"]),
            label=Label.from_value(str(raw["label"])),
            judged_at=str(raw.get("judged_at", "")),
            source=JudgmentSource.from_value(str(raw.get("source", "human"))),
        )

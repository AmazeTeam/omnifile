"""The closed vocabulary of everything Search can filter on.

Purpose:
    A single source of truth for which filter fields exist, what operators
    each allows, and (for enumerable fields) what values are legal -- used to
    validate every incoming FilterClause (schemas.py) and to build the
    GET /search/filters discovery response an LLM tool integration will
    eventually read. Adding a new filterable field later is one entry here,
    not a new query param + Query field + MetadataDB method the way the
    extension-only filter this replaces was built.

Why a closed registry, not "any field the caller names":
    A FilterClause's `field` ultimately becomes part of a SQL WHERE clause
    (metadata_storage/infrastructure/postgres.py). Letting an external
    caller's raw string choose which column that is would be the same shape
    of mistake agentic/domain/path_safety.py's `validate_move` exists to
    prevent for filesystem paths -- never let untyped external input reach a
    real operation directly, always re-validate against a closed,
    server-defined vocabulary. FILTER_REGISTRY is that vocabulary; the
    field->column mapping in postgres.py is a second, independent
    whitelist on top of it.

`source_type` is listed here (resolves_pre_fusion=False) purely so
GET /search/filters presents one complete, self-describing list of
everything Search can filter on. It is never actually resolved through this
registry's pre-fusion mechanism -- source_kind lives on the chunk, not the
file, so Query.source_type and its existing post-fusion
HybridSearchService._filter_by_source_type stay completely separate and
unchanged. A FilterClause naming "source_type" reaching
HybridSearchService._resolve_filters is a caller bug (see that method).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Callable

from omnifile.modules.shared.common import KNOWN_SEARCH_EXTENSIONS

if TYPE_CHECKING:
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB


class FilterValueType(str, Enum):
    STRING_ENUM = "string_enum"
    INTEGER = "integer"
    DATETIME = "datetime"
    PATH_PREFIX = "path_prefix"


class FilterOperator(str, Enum):
    IN = "in"
    EQ = "eq"
    GTE = "gte"
    LTE = "lte"
    BETWEEN = "between"
    PREFIX = "prefix"


@dataclass(frozen=True)
class FilterOptionSpec:
    """One legal value for a STRING_ENUM field, self-describing for the
    discovery API (e.g. "pdf" / "PDF")."""

    value: str
    label: str


@dataclass(frozen=True)
class FilterFieldSpec:
    name: str
    label: str
    description: str
    value_type: FilterValueType
    operators: tuple[FilterOperator, ...]
    # False only for source_type -- see module docstring.
    resolves_pre_fusion: bool
    options_resolver: "Callable[[MetadataDB], list[FilterOptionSpec]] | None" = None


def _extension_options(_metadata_db: "MetadataDB") -> list[FilterOptionSpec]:
    return [
        FilterOptionSpec(value=ext, label=ext.upper())
        for ext in sorted(KNOWN_SEARCH_EXTENSIONS)
    ]


def _source_type_options(_metadata_db: "MetadataDB") -> list[FilterOptionSpec]:
    # "document"/"image" -- the same UI-facing vocabulary Query.source_type
    # already uses, not the chunk's internal source_kind ("text"/"image").
    return [
        FilterOptionSpec(value="document", label="Documents"),
        FilterOptionSpec(value="image", label="Images"),
    ]


def build_filter_clause(field: str, operator: str, value: object) -> "FilterClause":
    """Coerce a raw field/operator/value (JSON-shaped -- from the wire or
    from an LLM tool call, neither of which has a native date type) into a
    validated FilterClause.

    ISO-8601 strings become real ``datetime`` objects for DATETIME fields
    (a bare string reaching psycopg would compare a ``timestamptz`` column
    against untyped text, which Postgres rejects); PATH_PREFIX (``folder``)
    values are normalized the same way ``normalize_folder_prefix`` already
    normalizes a folder path for ``count_by_path_prefixes``/removal, so a
    filter clause matches the same rows those features do.

    Shared by apps/api_shared/wire.py's ``parse_filter_clauses`` (the HTTP
    ``GET /search`` route) and modules/agentic/tools/search_tool.py (the
    chat agent's search tool) so both front doors onto the same filter
    system coerce identically -- one coercion rule, not two that could drift.

    Raises ValueError (unknown field, disallowed operator, malformed value)
    or KeyError/TypeError (a genuinely malformed clause shape) -- the same
    exceptions FilterClause's own validation already raises, so a caller
    doesn't need a second except block for "bad coercion" vs "bad clause".
    """
    from omnifile.modules.discoverer.domain.hashing import normalize_folder_prefix
    from omnifile.modules.shared.schemas import FilterClause

    spec = FILTER_REGISTRY.get(field)
    if spec is not None:
        if spec.value_type == FilterValueType.DATETIME:
            if operator == "between":
                value = [_parse_iso_datetime(v) for v in value]
            else:
                value = _parse_iso_datetime(value)
        elif spec.value_type == FilterValueType.PATH_PREFIX:
            value = normalize_folder_prefix(value)
    return FilterClause(field=field, operator=operator, value=value)


def _parse_iso_datetime(value: str):
    from datetime import datetime

    return datetime.fromisoformat(value)


FILTER_REGISTRY: dict[str, FilterFieldSpec] = {
    spec.name: spec
    for spec in [
        FilterFieldSpec(
            name="extension",
            label="File type",
            description="Restrict to files with one of the given extensions "
            '(lowercase, undotted, e.g. "pdf", "docx").',
            value_type=FilterValueType.STRING_ENUM,
            operators=(FilterOperator.IN,),
            resolves_pre_fusion=True,
            options_resolver=_extension_options,
        ),
        FilterFieldSpec(
            name="size_bytes",
            label="File size",
            description="Restrict to files whose size in bytes satisfies the given bound(s).",
            value_type=FilterValueType.INTEGER,
            operators=(FilterOperator.GTE, FilterOperator.LTE, FilterOperator.BETWEEN),
            resolves_pre_fusion=True,
        ),
        FilterFieldSpec(
            name="last_modified",
            label="Date modified",
            description="Restrict to files last modified (filesystem mtime) within the given "
            "ISO-8601 date/datetime bound(s).",
            value_type=FilterValueType.DATETIME,
            operators=(FilterOperator.GTE, FilterOperator.LTE, FilterOperator.BETWEEN),
            resolves_pre_fusion=True,
        ),
        FilterFieldSpec(
            name="indexed_at",
            label="Date indexed",
            description="Restrict to files indexed within the given ISO-8601 date/datetime "
            "bound(s).",
            value_type=FilterValueType.DATETIME,
            operators=(FilterOperator.GTE, FilterOperator.LTE, FilterOperator.BETWEEN),
            resolves_pre_fusion=True,
        ),
        FilterFieldSpec(
            name="folder",
            label="Folder",
            description="Restrict to files under the given folder path (and its subfolders).",
            value_type=FilterValueType.PATH_PREFIX,
            operators=(FilterOperator.EQ, FilterOperator.PREFIX),
            resolves_pre_fusion=True,
            # No options_resolver: there is no first-class folder/source entity
            # in the backend (see indexing.py's module docstring) -- the
            # frontend sources folder choices from Library's own store.
        ),
        FilterFieldSpec(
            name="source_type",
            label="Content type",
            description="Restrict to a document's own text, or text derived from an "
            "embedded/standalone image. Applied separately from other filters -- see "
            "Query.source_type.",
            value_type=FilterValueType.STRING_ENUM,
            operators=(FilterOperator.IN,),
            resolves_pre_fusion=False,
            options_resolver=_source_type_options,
        ),
    ]
}

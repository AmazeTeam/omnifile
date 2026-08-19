"""The graph node functions.

Each is a higher-order function closed over :class:`AgentDeps`, returning the
actual LangGraph node ``(state) -> state-update``. Only ``execute_moves`` (via
IFileOps) mutates anything, and only after ``human_approval``.

Per the design (§7): the ONLY LLM node is ``propose_scheme``. Everything else is
deterministic. propose_scheme degrades to a group-by-kind fallback when no LLM
is configured or its output is unusable, so the pipeline never breaks.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from langgraph.types import interrupt

from omnifile.modules.agentic.domain.entities import (
    FileProfile,
    Move,
    SchemeFolder,
)
from omnifile.modules.agentic.domain.path_safety import (
    canonical,
    sanitize_folder_path,
    validate_move,
)
from omnifile.modules.agentic.domain.state import OrganizationState
from omnifile.modules.agentic.domain.taxonomy import (
    CONFIDENCE_ORDER,
    canonicalise,
    comparison_key,
    is_generic,
    merge_duplicate_folders,
    normalise_confidence,
)

if TYPE_CHECKING:
    from omnifile.modules.agentic.application.deps import AgentDeps

logger = logging.getLogger(__name__)

Node = Callable[[OrganizationState], dict]


def _norm(path) -> str:
    """Normalised absolute path key for matching scanned files to metadata."""
    return os.path.normcase(os.path.abspath(str(path)))


# ── scan_folder ─────────────────────────────────────────────────────────────


def scan_folder(deps: "AgentDeps") -> Node:
    """List the files in the target folder (filesystem only; no indexing).

    Walks explicitly rather than via ``rglob`` because a recursive scan needs
    three things ``rglob`` does not give: a visited set (a symlinked directory
    pointing at an ancestor otherwise recurses until the file cap truncates it,
    producing a silently wrong file list rather than an error), a depth bound,
    and the chance to skip a directory *without* descending into it -- which is
    what makes excluding ``node_modules`` cost nothing instead of costing a full
    traversal that is then filtered.
    """

    def _node(state: OrganizationState) -> dict:
        folder = Path(state["folder_path"])
        recursive = state.get("recursive", deps.config.recursive)
        if not folder.exists() or not folder.is_dir():
            return {"discovered_files": [], "errors": [f"Folder not found: {folder}"]}

        files: list[str] = []
        existing_folders: list[str] = []
        # Canonical paths of directories already walked. Keyed on the resolved
        # path, so a symlink and its target count as the same directory however
        # they were reached.
        visited: set[str] = {canonical(folder)}
        truncated = False

        def walk(directory: Path, depth: int) -> None:
            nonlocal truncated
            try:
                entries = sorted(directory.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                # Unreadable directory (permissions, a disconnected network
                # share, a path that vanished mid-walk). Skipping it loses part
                # of the tree; failing the whole scan loses all of it.
                logger.warning("Skipping unreadable directory %s", directory)
                return
            for entry in entries:
                if len(files) >= deps.config.max_files:
                    truncated = True
                    return
                try:
                    is_dir = entry.is_dir()
                except OSError:
                    continue  # broken symlink / race with a delete
                if is_dir:
                    if not recursive or depth >= deps.config.max_scan_depth:
                        continue
                    if entry.name in deps.config.excluded_dirs or entry.name.startswith("."):
                        continue
                    key = canonical(entry)
                    if key in visited:
                        continue  # symlink loop, or a junction pointing upward
                    visited.add(key)
                    existing_folders.append(
                        entry.relative_to(folder).as_posix()
                    )
                    walk(entry, depth + 1)
                elif entry.is_file() and not entry.name.startswith("."):
                    files.append(str(entry))

        walk(folder, 0)

        warnings: list[str] = []
        if truncated:
            warnings.append(
                f"Only the first {deps.config.max_files} files were considered "
                "(scan limit); organize a narrower folder to cover the rest."
            )
        logger.info(
            "scan_folder: %d file(s), %d existing folder(s) under %s (recursive=%s)",
            len(files), len(existing_folders), folder, recursive,
        )
        return {
            "discovered_files": files,
            "existing_folders": existing_folders,
            "warnings": warnings,
        }

    return _node


# ── profile_files (deterministic: reads existing metadata, no LLM) ──────────


def profile_files(deps: "AgentDeps") -> Node:
    """Build a FileProfile per file, reusing already-indexed metadata."""

    def _node(state: OrganizationState) -> dict:
        folder = state["folder_path"]
        by_path = _index_metadata(deps, folder)

        profiles: list[FileProfile] = []
        warnings: list[str] = list(state.get("warnings", []))
        for raw in state.get("discovered_files", []):
            path = Path(raw)
            record = by_path.get(_norm(path))
            ext = path.suffix.lower()
            if record is not None:
                profiles.append(FileProfile(
                    path=path, name=path.name, extension=ext,
                    size_bytes=record.basic.size_bytes or _size(path),
                    indexed=True, job_id=record.job_id,
                    title=record.inferred.title, summary=record.inferred.summary,
                    language=record.inferred.language,
                    author=record.inferred.author, page_count=record.inferred.page_count,
                    source_kind=_source_kind(deps, ext),
                    parent_folder=_parent_folder(folder, path),
                ))
            else:
                profiles.append(FileProfile(
                    path=path, name=path.name, extension=ext,
                    size_bytes=_size(path), indexed=False,
                    source_kind=_source_kind(deps, ext),
                    parent_folder=_parent_folder(folder, path),
                ))

        unindexed = sum(1 for p in profiles if not p.indexed)
        if unindexed:
            warnings.append(
                f"{unindexed} file(s) are not indexed; grouped by name/type only."
            )
        return {"file_profiles": profiles, "warnings": warnings}

    return _node


def _index_metadata(deps: "AgentDeps", folder: str) -> dict:
    """Map normalised path -> MetadataRecord for every indexed file under folder.

    One prefix query plus one batched fetch. This used to be the prefix query
    plus ``get_by_job_id`` per result -- an N+1 that was merely slow at the old
    200-file cap and is a pool-exhausting problem at the current one.
    """
    if deps.metadata_db is None:
        return {}
    try:
        job_ids = deps.metadata_db.list_job_ids_by_path_prefix(str(folder))
        records = deps.metadata_db.get_many_by_job_ids(job_ids)
    except Exception:  # noqa: BLE001 - profiling degrades to filesystem-only
        logger.warning("Metadata lookup failed; profiling from filesystem only.", exc_info=True)
        return {}
    # Keyed by normalised path, so the string-prefix over-match in
    # list_job_ids_by_path_prefix ("F:/Docs" also matching "F:/Docs-old") is
    # harmless: extra records simply sit in the map and are never looked up.
    return {
        _norm(record.basic.path): record
        for record in records
        if record.basic.path is not None
    }


def _parent_folder(root: "str | Path", path: Path) -> str | None:
    """The file's existing folder, relative to the organized root.

    ``None`` for a file sitting loose at the root. This is what "already
    correctly filed" is judged against in plan_moves, and what tells the model
    which folders the user has already built.
    """
    try:
        relative = path.parent.relative_to(Path(root))
    except ValueError:
        return None  # outside the root; plan_moves rejects it anyway
    text = relative.as_posix()
    return None if text in {"", "."} else text


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _source_kind(deps: "AgentDeps", ext: str) -> str:
    return "image" if ext in deps.config.image_extensions else "text"


# ── propose_scheme (the ONE LLM node) ───────────────────────────────────────


def propose_scheme(deps: "AgentDeps") -> Node:
    """Ask the LLM for a taxonomy; fall back to group-by-kind if unavailable."""

    def _node(state: OrganizationState) -> dict:
        profiles: list[FileProfile] = state.get("file_profiles", [])
        if not profiles:
            return {"scheme": []}

        feedback = (state.get("approval") or {}).get("feedback")
        notes: list[str] = []
        result = (
            _llm_scheme(deps, state, profiles, feedback, notes)
            if deps.llm_client
            else None
        )
        if result:
            scheme, unclassified, metrics = result
            scheme = _shape_taxonomy(deps, scheme)
            # Files the model never placed, or whose batch failed outright, are
            # given the configured fallback category at `unknown` confidence.
            # That routes them to the review lane -- visible, counted, and left
            # exactly where they are -- instead of dropping out of the plan.
            if unclassified:
                scheme = scheme + [SchemeFolder(
                    name=sanitize_folder_path(
                        deps.config.taxonomy.fallback_category, deps.config.max_depth
                    ) or "Unclassified",
                    rationale="Could not be classified; left in place for review.",
                    file_paths=sorted((p.path for p in unclassified), key=lambda x: str(x).lower()),
                    confidence="unknown",
                )]
            return {
                "scheme": scheme,
                "llm_metrics": metrics,
                "warnings": list(state.get("warnings", [])) + notes,
            }

        # The fallback groups by extension, so it answers a question nobody
        # asked: "PDF files" instead of a topic. On its own that is
        # indistinguishable from the LLM genuinely deciding these files belong
        # together, and the difference matters -- a rate-limited request looks
        # exactly like a bad taxonomy. Say which one happened. `warnings` has
        # no reducer (domain/state.py), so carry the earlier ones forward or
        # this write drops them.
        reason = (
            "no language model is configured"
            if deps.llm_client is None
            else "the language model call did not return a usable grouping"
        )
        return {
            "scheme": _fallback_scheme(profiles),
            "warnings": list(state.get("warnings", []))
            + notes
            + [f"Grouped by file type because {reason}."],
        }

    return _node


def _llm_scheme(
    deps, state, profiles, feedback, notes: list[str]
) -> "tuple[list[SchemeFolder], list[FileProfile], dict] | None":
    """Classify every file and return ``(scheme, unclassified, metrics)``.

    Batching is token-aware rather than a fixed file count (see
    application/batching.py): entries vary by an order of magnitude once
    summaries and content excerpts are included, so "60 files" was sometimes a
    2k-token request and sometimes a 12k one -- and the large ones were
    rejected outright by the provider, taking their files with them.

    Every batch ends in a recorded outcome. A batch that fails after retries
    and splitting returns its files in ``unclassified`` rather than vanishing,
    which is what makes the completeness guarantee in ``plan_moves`` possible.

    Later batches are told which categories the earlier ones established, so
    the taxonomy converges instead of each batch inventing a parallel one.
    Whatever still diverges is resolved deterministically afterwards against
    the canonical taxonomy.
    """
    from omnifile.modules.agentic.application.batching import (
        compute_budget,
        estimate_entry_tokens,
        estimate_tokens,
        plan_batches,
    )
    from omnifile.modules.agentic.application.llm_policy import (
        CallMetrics,
        RateLimiter,
        run_batch,
    )

    limits = deps.config.provider_limits
    goal = state.get("goal") or "Organize these files into clear topic/type folders."
    existing = _existing_vocabulary(state, profiles)
    metrics = CallMetrics()

    entries = [(index, profile, _listing_entry(index, profile, deps))
               for index, profile in enumerate(profiles)]

    # Everything in the request that is not a file entry, measured rather than
    # assumed so the budget stays right if the prompt is edited.
    overhead = estimate_tokens(
        _SYSTEM_PROMPT + json.dumps(
            {"goal": goal, "feedback": feedback, "existing_folders": existing,
             "categories_already_used": [], "allowed_categories": _allowed_categories(deps)},
            ensure_ascii=False),
        limits,
    )
    budget = compute_budget(limits, overhead)
    if budget.usable <= 0:
        notes.append(
            "The configured provider limits leave no room for file data "
            "(max_request_tokens is too small for max_output_tokens plus the prompt)."
        )
        return None

    batches = plan_batches(
        entries,
        cost=lambda e: estimate_entry_tokens(e[2], limits),
        budget=budget,
        max_items=deps.config.batch_size,
        min_items=deps.config.min_batch_size,
    )
    limiter = RateLimiter(limits)

    combined: list[SchemeFolder] = []
    unclassified: list[FileProfile] = []
    established: list[str] = []

    for batch in batches:
        def send(items, _established=established):
            return _send_batch(deps, items, goal, feedback, existing, _established, metrics)

        results = run_batch(
            batch, send=send, limits=limits, metrics=metrics, limiter=limiter,
            estimate=lambda items: sum(estimate_entry_tokens(e[2], limits) for e in items)
            + overhead + limits.max_output_tokens,
        )
        for result in results:
            if result.ok and result.parsed:
                folders, missing = result.parsed
                combined.extend(folders)
                unclassified.extend(missing)
                for folder in folders:
                    if folder.name not in established:
                        established.append(folder.name)
            else:
                # Terminal failure for this batch: its files are handed back so
                # they are reported and left in place, never silently dropped.
                unclassified.extend(profile for _i, profile, _e in result.items)

    if metrics.failed_batches:
        notes.append(
            f"{metrics.failed_batches} classification request(s) could not be completed "
            f"after {limits.max_retries} retries; {len(unclassified)} file(s) were left "
            "where they are and are listed for review."
        )
    if metrics.splits:
        notes.append(
            f"{metrics.splits} request(s) were automatically split to fit the provider's "
            "size limits."
        )
    if not combined and not unclassified:
        return None
    return combined, unclassified, metrics.as_dict()


def _send_batch(deps, items, goal, feedback, existing, established, metrics=None):
    """Issue one classification request. Returns ``(parsed, outcome)``.

    ``parsed`` is ``(folders, files_the_model_omitted)``. Reconciling the reply
    against the batch is what closes the silent-loss hole: a model that simply
    left twenty files out of its answer used to have them disappear from the
    plan with nothing recorded.
    """
    from omnifile.modules.agentic.application.llm_policy import Outcome
    from omnifile.modules.shared.schemas import Message, Role, TextContent

    payload = {
        "goal": goal,
        "feedback": feedback,
        "max_depth": deps.config.max_depth,
        # The folders the user already built, and the categories earlier
        # batches settled on. Both are naming vocabulary, not instructions.
        "existing_folders": existing,
        "categories_already_used": established,
        "files": [entry for _index, _profile, entry in items],
    }
    allowed = _allowed_categories(deps)
    if allowed:
        payload["allowed_categories"] = allowed
        payload["fallback_category"] = deps.config.taxonomy.fallback_category

    messages = [
        Message(role=Role.SYSTEM, content=[TextContent(text=_SYSTEM_PROMPT)]),
        Message(role=Role.USER,
                content=[TextContent(text=json.dumps(payload, ensure_ascii=False))]),
    ]
    answer = deps.llm_client.generate(messages)

    # Token accounting is recorded for EVERY reply, including truncated and
    # malformed ones -- those cost real tokens too, and a usage figure that
    # only counted successes would understate what a difficult run actually
    # spent.
    if metrics is not None:
        metrics.prompt_tokens += getattr(answer, "prompt_tokens", None) or 0
        metrics.completion_tokens += getattr(answer, "completion_tokens", None) or 0

    # Truncation is detected before parsing, because a cut-off reply and a
    # nonsense reply both fail to parse while needing opposite responses:
    # truncation is fixed by splitting the batch, nonsense by retrying it.
    if getattr(answer, "finish_reason", None) == "length":
        return None, Outcome.TRUNCATED

    by_index = {index: profile for index, profile, _entry in items}
    folders = _parse_scheme((answer.text or "").strip(), by_index)
    if folders is None:
        return None, Outcome.MALFORMED

    placed = {str(path) for folder in folders for path in folder.file_paths}
    missing = [profile for profile in by_index.values() if str(profile.path) not in placed]
    return (folders, missing), Outcome.OK


def _allowed_categories(deps) -> list[str]:
    """The canonical categories to offer the model, or [] when unconstrained.

    Sent as guidance so the model's first choice is usually already canonical;
    the deterministic mapping afterwards is what actually enforces it. Prompt
    and enforcement agreeing produces fewer fallbacks than enforcement alone.
    """
    taxonomy = deps.config.taxonomy
    return list(taxonomy.categories) if taxonomy.enabled else []


def _existing_vocabulary(state, profiles) -> list[str]:
    """Folder names the user already uses, most-populated first.

    Ranked by how many files actually live in them so a deep, empty scaffold
    does not outrank the two folders the user genuinely files things into.
    Capped, because this is a hint and a long list would crowd out the files.
    """
    counts: dict[str, int] = {}
    for profile in profiles:
        if profile.parent_folder:
            counts[profile.parent_folder] = counts.get(profile.parent_folder, 0) + 1
    for name in state.get("existing_folders", []) or []:
        counts.setdefault(name, 0)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [name for name, _ in ranked[:40]]


def _content_excerpt(p: FileProfile, deps: "AgentDeps") -> str | None:
    """The most useful content the index already holds for this file.

    Starts from the stored summary (the document's opening) and extends it with
    the file's first few chunks, which are already sitting in the chunk store
    from indexing. Deduplicated by prefix so the summary and the first chunk --
    which overlap heavily, since both begin at the start of the document -- are
    not both spent on the same sentences.

    Read-only and best-effort: a missing chunk store, an unindexed file or a
    failed query all degrade to the summary alone rather than failing the run.
    """
    budget = max(0, deps.config.content_chars_per_file)
    if budget == 0:
        return None

    pieces: list[str] = []
    if p.summary:
        pieces.append(p.summary.strip())

    if deps.chunk_store is not None and p.job_id and deps.config.chunks_per_file > 0:
        try:
            chunks = deps.chunk_store.get_by_job_id(p.job_id)[: deps.config.chunks_per_file]
        except Exception:  # noqa: BLE001 - richer input is an optimisation, not a requirement
            logger.debug("Chunk lookup failed for %s; using summary only.", p.job_id)
            chunks = []
        for chunk in chunks:
            text = (getattr(chunk, "text", "") or "").strip()
            if not text:
                continue
            # Skip a chunk the summary already covers: both start at the top of
            # the document, so the first chunk is usually a superset of it.
            if any(text.startswith(seen[:80]) or seen.startswith(text[:80])
                   for seen in pieces):
                continue
            pieces.append(text)

    joined = "\n".join(pieces).strip()
    if not joined:
        return None
    # Collapse whitespace before truncating so the budget buys content rather
    # than the blank lines and indentation extraction leaves behind.
    joined = " ".join(joined.split())
    return joined[:budget]


def _listing_entry(index: int, p: FileProfile, deps: "AgentDeps") -> dict:
    """One file's entry for the LLM prompt: always the basics, plus whatever
    stored metadata (title/summary/language) is available.
    Fields with nothing to say are simply omitted, so an unindexed file still
    gets a usable (if thinner) entry instead of a wall of nulls.

    Identified by an opaque index, never by path. Two reasons, both real:

    1. Disclosure. The absolute path of every file leaked the user's directory
       layout -- and their account name, via C:/Users/<name> -- to a third-party
       API on every organize run. None of that helps the model group files;
       the filename alone carries the naming signal.
    2. Containment. The model can no longer *express* a path, so a scheme
       influenced by an injected document cannot name one. plan_moves already
       re-validates every path (domain/path_safety.py); this removes the
       attacker's vocabulary rather than just checking what they said.

    Key order roughly follows the signal-strength ranking the prompt asks the
    model to weight by (content, title, filename, ... extension last).

    Content width is bounded by ``AgentConfig.content_chars_per_file`` rather
    than by the summary field's own length. The measured problem: the same
    document at 260 and 54,000 characters produced byte-identical predictions
    in every run, because ``metadata.summary`` holds only the first ~500
    characters and this function then truncated that to 300 -- so anything a
    document said after its opening was invisible. The excerpt below widens
    that window using chunks ALREADY in the index, so the representation
    carries more relevant content without re-extraction and without sending
    whole documents.
    """
    entry: dict = {"id": index}
    excerpt = _content_excerpt(p, deps)
    if excerpt:
        entry["content"] = excerpt
    if p.title:
        entry["title"] = p.title
    entry["filename"] = p.name
    # The folder the file is in *now* -- a relative folder name, never an
    # absolute path, so it carries the organising signal ("this is already in
    # Work/Invoices") without reintroducing the disclosure this function was
    # written to prevent.
    if p.parent_folder:
        entry["current_folder"] = p.parent_folder
    # author and page_count are deliberately NOT sent. Neither groups files by
    # topic -- the prompt weights content/title/filename far above them -- and
    # author is a person's name, so sending it to a hosted provider is a
    # privacy cost with no matching benefit. language is kept: it genuinely
    # separates otherwise-similar documents.
    if p.language:
        entry["metadata"] = {"language": p.language}
    entry["ext"] = p.extension
    entry["kind"] = p.source_kind
    return entry


# Two rules that used to live here are gone, and deliberately: the plea to
# normalise near-duplicate names, and the plea never to create two folders
# meaning the same thing. Both are now enforced after parsing by
# domain/taxonomy.merge_duplicate_folders, which cannot forget. Asking the
# model for a property a pure function can guarantee just spends context on an
# outcome that was never actually guaranteed.
_SYSTEM_PROMPT = (
    "You are an expert digital librarian organising a user's files by MEANING, "
    "not by file type. You receive a JSON object with a list of files; each "
    "entry has a numeric id and a filename, and — when available from a prior "
    "indexing step — a content excerpt, a title, the folder it currently sits "
    "in, and its language. Weigh the signals in this order, strongest first: "
    "(1) content, (2) title, (3) filename, (4) current_folder, (5) extension "
    "— the content excerpt should dominate your decision whenever it is "
    "present, since it best captures what the file is actually about. "
    "Extension is a last-resort fallback, never a first choice.\n\n"
    "For each file, briefly reason to yourself about its semantic topic, its "
    "purpose (e.g. invoice, paper, photo, contract, textbook), and which other "
    "files it belongs with — even if their filenames look nothing alike — then "
    "decide its folder. Do not show this reasoning in your output; only the "
    "final JSON.\n\n"
    "CHOOSE FROM THE ALLOWED CATEGORIES. When the input contains "
    "'allowed_categories', every folder name you return MUST be copied exactly "
    "from that list. Do not invent a category, do not reword one, and do not "
    "add or remove levels. If no listed category genuinely fits a file, put it "
    "in the category named in 'fallback_category' rather than inventing "
    "something — an honest fallback is more useful than a confident wrong "
    "folder. When 'allowed_categories' is absent you may propose your own "
    "names, following the naming rules below.\n\n"
    "BUILD A HIERARCHY. A folder name is a RELATIVE PATH whose levels are "
    "separated by '/'. Group related specific categories under a shared parent, "
    "e.g. 'Engineering/Computer Vision', 'Personal/Certificates', "
    "'Management/Project Reports'. Use at most the number of levels given by "
    "'max_depth' in the input. Use one level when a category has no meaningful "
    "siblings — do not invent a parent just to add depth. Never use an absolute "
    "path, a drive letter, '..', or a leading '/'.\n\n"
    "REUSE WHAT THE USER ALREADY HAS. 'existing_folders' lists folders that "
    "already exist in the user's directory, and 'categories_already_used' "
    "lists categories chosen for files you were shown earlier. When a file "
    "fits one of these, use that exact name rather than coining a synonym. "
    "Introduce a new category only when nothing listed genuinely fits.\n\n"
    "Naming rules:\n"
    "- Name folders after the topic/subject/theme: 'Finance', 'Research', "
    "'University', 'Personal', 'Medical', 'Legal', 'Books', 'Work', 'Photos'.\n"
    "- Prefer the MOST SPECIFIC subfield the summary/title actually names over "
    "a broad parent — a file specifically about recommender systems belongs in "
    "'Recommender Systems', not 'Artificial Intelligence'. Treat 'Computer "
    "Vision', 'Natural Language Processing', 'Large Language Models', "
    "'Recommender Systems', 'Machine Learning', 'Deep Learning' and "
    "'Reinforcement Learning' as distinct siblings under a shared parent — "
    "never merge them into each other.\n"
    "- NEVER return a placeholder category such as 'Misc', 'Other', 'Unsorted', "
    "'Uncategorized', 'Review', 'Documents' or 'Files'. These are rejected "
    "deterministically and the file is routed to the fallback category anyway, "
    "so returning one only loses information about why.\n"
    "- Keep each level short and human-friendly (1-4 words), Title Case.\n\n"
    "OUTPUT DISCIPLINE. Return ONLY the JSON object. Keep 'rationale' to a "
    "short phrase (at most eight words) naming the shared topic — long "
    "explanations consume the reply budget and cause the answer to be cut off, "
    "which costs the whole batch. Do not restate the input.\n\n"
    "CONFIDENCE. Give every folder a confidence of 'high', 'medium', 'low' or "
    "'unknown', reflecting how strongly the evidence supports putting THESE "
    "files in THAT category:\n"
    "- 'high': the summary or title clearly establishes the topic.\n"
    "- 'medium': the filename or current folder strongly implies it.\n"
    "- 'low': a plausible guess from weak evidence.\n"
    "- 'unknown': no real evidence; you are grouping by file type only.\n"
    "Files in low/unknown folders are NOT moved — they are shown to the user "
    "for review. So do not inflate confidence to force a file somewhere: "
    "saying 'low' is how you leave an unclear file alone, and it is always "
    "the right answer when you would otherwise be guessing.\n\n"
    "Return ONLY a JSON object:\n"
    '{"folders": [{"name": "<Parent/Child>", "rationale": "<why>", '
    '"confidence": "high", "files": [<id>, ...]}]}\n'
    "In 'files', list the numeric id of each file exactly as given in the "
    "input — never a path or filename. Assign every file to exactly one "
    "folder. rationale should briefly name the shared topic the files have in "
    "common. No prose, no markdown outside the JSON — just the JSON object."
)


def _json_object(text: str) -> str | None:
    """The first complete JSON object in ``text``, ignoring anything after it.

    Scanning for the matching brace rather than taking ``rfind("}")``: the
    model intermittently appends a stray brace after an otherwise well-formed
    answer -- observed verbatim as ``...}]}}`` -- and the last-brace approach
    swallows it, so ``json.loads`` rejects a perfectly good taxonomy and the
    whole scheme is discarded for the group-by-extension fallback. That is the
    flakiness where the same folder clusters semantically one moment and comes
    back as "PDF files" the next.

    Braces inside string values are skipped, so a folder name or rationale
    containing one cannot end the scan early.
    """
    start = text.find("{")
    if start < 0:
        return None

    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None  # truncated output -- never closed


def _parse_scheme(raw: str, by_index) -> list[SchemeFolder] | None:
    """Parse the LLM's JSON (tolerating ``` fences) into SchemeFolders.

    ``by_index`` maps the ids that were actually put in this request's listing
    to their profiles. Passed in rather than re-derived by enumeration, because
    batching means a request's ids are a *slice* of the run's files, not
    ``range(len(profiles))`` -- rebuilding them locally would map every batch's
    ids back onto the first N files and cheerfully move the wrong ones.
    """
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    payload = _json_object(text)
    if payload is None:
        return None
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return None

    # The model returns ids into the listing it was given, so every path in the
    # resulting scheme is one *we* supplied -- a path can never originate from
    # model output. An id that is out of range, repeated, or not an integer is
    # dropped rather than guessed at.
    by_id = {index: profile.path for index, profile in by_index.items()}
    folders: list[SchemeFolder] = []
    for entry in data.get("folders", []):
        # A name that survives nothing (empty, absolute, pure traversal) drops
        # the whole folder rather than becoming "Uncategorized": inventing a
        # destination for files whose proposed destination was rejected is how
        # a refused answer turns into a move nobody asked for.
        name = sanitize_folder_path(entry.get("name", ""), _MAX_TAXONOMY_DEPTH)
        if name is None:
            continue
        paths: list[Path] = []
        seen_ids: set[int] = set()
        for raw_id in entry.get("files", []):
            try:
                file_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            if file_id in by_id and file_id not in seen_ids:
                seen_ids.add(file_id)
                paths.append(by_id[file_id])
        if paths:
            # A MISSING confidence means "high", not "unknown". Absence of a
            # signal is not evidence of a weak one: a model that ignores the
            # confidence field entirely (or an older prompt, or a caller
            # supplying its own scheme) would otherwise have every file held
            # back for review, and organization that silently does nothing is a
            # worse failure than organization that acts on its best guess.
            # An explicitly weak or unrecognised value is still honoured.
            confidence = (
                normalise_confidence(entry["confidence"])
                if "confidence" in entry
                else "high"
            )
            folders.append(SchemeFolder(
                name=name,
                rationale=str(entry.get("rationale", "")),
                file_paths=paths,
                confidence=confidence,
            ))
    return folders or None


# Upper bound on taxonomy depth applied at parse time, independent of the
# per-run AgentConfig.max_depth: the parser is reachable from tests and future
# callers that have no config, and a depth bound is a safety property (path
# length, MAX_PATH) rather than a preference.
_MAX_TAXONOMY_DEPTH = 4


def _shape_taxonomy(deps: "AgentDeps", folders: list[SchemeFolder]) -> list[SchemeFolder]:
    """Turn raw model output into a taxonomy worth creating on disk.

    Deterministic passes, each replacing something the prompt used to merely
    ask the model for:

    1. **Canonicalise.** Every proposed category is resolved against the
       configured taxonomy (exact / alias / fuzzy / fallback). This is what
       stops ``HR/Recruiting`` and ``HR/Recruitment`` from being two folders and
       what makes the same corpus produce the same folder names on every run.
       With an empty taxonomy this is a no-op and the model's own names survive.
    2. **Reject generic names.** ``Unsorted``/``Review``/``Uncategorized`` are
       the names a classifier reaches for when it has nothing to say. They are
       routed to the configured fallback instead of becoming directories whose
       only meaning is "gave up".
    3. **Merge duplicates**, including across batches -- where the model cannot
       be consistent because it never saw the other batch.
    4. **Fold undersized leaves** into their parent, so a lone file does not get
       a directory of its own to hide in.
    5. **Sort**, so an unchanged corpus produces an identically ordered plan and
       any diff the user sees is a real change rather than reordering.
    """
    taxonomy = deps.config.taxonomy
    from omnifile.config.organization_taxonomy import GENERIC_NAMES

    resolved: list[SchemeFolder] = []
    for folder in folders:
        name = folder.name
        if is_generic(name, GENERIC_NAMES):
            name, how = taxonomy.fallback_category, "fallback"
        else:
            name, how = canonicalise(name, taxonomy)
        safe = sanitize_folder_path(name, deps.config.max_depth)
        if safe is None:
            safe = sanitize_folder_path(taxonomy.fallback_category, deps.config.max_depth)
            how = "fallback"
        if safe is None:
            continue  # nothing usable, and inventing a name would be worse
        folder.name = safe
        if how == "fallback":
            # We could not map this to a real category, so whatever the model
            # said about its own confidence no longer applies to where the file
            # is actually going. Forcing `unknown` sends it to the review lane,
            # which LEAVES IT WHERE IT IS -- rather than confidently moving it
            # into a folder whose only meaning is "we could not classify this".
            folder.confidence = "unknown"
            folder.rationale = folder.rationale or "No matching category; left for review."
        resolved.append(folder)

    folders = merge_duplicate_folders(resolved)

    # A leaf holding fewer than min_folder_size files is not worth a directory,
    # but only if it HAS a parent to fold into -- a small top-level category has
    # nowhere to go, and inventing one would be worse than leaving it. Canonical
    # categories are exempt: they exist because a human decided they should, and
    # collapsing them would defeat the point of having a fixed taxonomy.
    canonical_keys = {comparison_key(c) for c in taxonomy.categories}
    kept: list[SchemeFolder] = []
    for folder in folders:
        parent, _, _ = folder.name.rpartition("/")
        too_small = len(folder.file_paths) < deps.config.min_folder_size
        if parent and too_small and comparison_key(folder.name) not in canonical_keys:
            folder.name = parent
        kept.append(folder)

    kept = merge_duplicate_folders(kept)
    # Sorted by name, and each folder's own members sorted too: stable ordering
    # is part of producing the same plan for the same input.
    for folder in kept:
        folder.file_paths.sort(key=lambda p: str(p).lower())
    kept.sort(key=lambda f: f.name.lower())
    return kept


def _fallback_scheme(profiles) -> list[SchemeFolder]:
    """Deterministic backup: group by source kind then extension.

    Confidence is ``unknown`` throughout, which is not cosmetic: it means
    plan_moves leaves these files where they are and reports them for review.
    Grouping by extension answers a question nobody asked, so it is offered as
    information rather than executed as a decision.
    """
    buckets: dict[str, list[Path]] = {}
    for p in profiles:
        label = "Images" if p.source_kind == "image" else (
            p.extension.lstrip(".").upper() + " files" if p.extension else "Other"
        )
        buckets.setdefault(label, []).append(p.path)
    return [
        SchemeFolder(name=sanitize_folder_path(name) or "Other",
                     rationale="Grouped by file type.",
                     file_paths=paths, confidence="unknown")
        for name, paths in sorted(buckets.items())
    ]


# ── plan_moves (deterministic) ──────────────────────────────────────────────


def plan_moves(deps: "AgentDeps") -> Node:
    """Turn the scheme into concrete, scope-confined, collision-free moves."""

    def _node(state: OrganizationState) -> dict:
        folder = Path(state["folder_path"]).resolve()
        # path -> job_id, so each move can carry the id metadata.path updates key on.
        profiles = state.get("file_profiles", [])
        job_by_path = {_norm(p.path): p.job_id for p in profiles if p.job_id}
        folder_by_path = {_norm(p.path): p.parent_folder for p in profiles}
        # The authoritative set of files the user actually offered. Derived from
        # the scan, never from the model's reply, so a scheme naming a path that
        # was never scanned cannot smuggle it into the plan.
        allowed_sources = _scanned_sources(state)
        floor = CONFIDENCE_ORDER.get(deps.config.min_move_confidence, 2)
        moves: list[Move] = []
        review: list[Move] = []
        warnings: list[str] = list(state.get("warnings", []))
        planned_dsts: set[str] = set()

        for sf in state.get("scheme", []):
            # Re-validated here even though _parse_scheme already sanitised it:
            # a SchemeFolder can also arrive from a test, a future caller, or an
            # "edit" round-trip, and this is the last point before a name
            # becomes a real directory path.
            safe_name = sanitize_folder_path(sf.name, deps.config.max_depth)
            if safe_name is None:
                warnings.append(f"Skipped folder '{sf.name}': unusable folder name.")
                continue
            target_dir = folder
            for segment in safe_name.split("/"):
                target_dir = target_dir / segment
            confident_enough = CONFIDENCE_ORDER.get(sf.confidence, 0) >= floor

            for src in sf.file_paths:
                src = Path(src)
                dst = target_dir / src.name
                # Every proposed move is re-derived from untrusted model output,
                # so it passes the deterministic gate before it can be planned.
                reason = validate_move(folder, src, dst, allowed_sources)
                if reason == "source and destination are the same file":
                    # Already exactly where the plan wants it. Recorded rather
                    # than silently dropped: it is the single most reassuring
                    # number on the preview screen ("380 files are already
                    # filed correctly"), and dropping it made the counts imply
                    # those files had never been looked at.
                    review.append(Move(
                        src=src, dst=src, reason="Already in the proposed folder.",
                        status="skipped", job_id=job_by_path.get(_norm(src)),
                        category=safe_name, confidence=sf.confidence,
                    ))
                    continue
                if reason is not None:
                    warnings.append(f"Skipped {src.name}: {reason}.")
                    continue

                # Already correctly filed. Compared on the normalised category
                # key, not the raw string, so a user's "Machine Learning" folder
                # satisfies a proposed "machine learning" instead of the file
                # being moved into a near-identical sibling. This is what keeps
                # a recursive run from flattening a structure the user built.
                current = folder_by_path.get(_norm(src))
                if current and _same_category(current, safe_name):
                    review.append(Move(
                        src=src, dst=src, reason="Already filed under a matching folder.",
                        status="skipped", job_id=job_by_path.get(_norm(src)),
                        category=safe_name, confidence=sf.confidence,
                    ))
                    continue

                if not confident_enough:
                    # Proposed, shown, and deliberately not executed. The file
                    # stays where it is; the suggestion is still surfaced so the
                    # user can act on it themselves.
                    review.append(Move(
                        src=src, dst=dst,
                        reason=sf.rationale or f"Suggested: {safe_name}",
                        status="review", job_id=job_by_path.get(_norm(src)),
                        category=safe_name, confidence=sf.confidence,
                    ))
                    continue

                if len(moves) >= deps.config.max_files:
                    # An operation cap the model cannot argue its way past. Bounds
                    # the blast radius of any single approval, however the plan
                    # was arrived at.
                    warnings.append(
                        f"Plan truncated at {deps.config.max_files} moves "
                        "(operation limit)."
                    )
                    break
                dst = _dedupe(deps, dst, planned_dsts)
                planned_dsts.add(_norm(dst))
                moves.append(Move(src=src, dst=dst, reason=sf.rationale or f"-> {safe_name}",
                                  job_id=job_by_path.get(_norm(src)),
                                  category=safe_name, confidence=sf.confidence))
            else:
                continue
            break

        # Writability pre-check: warn BEFORE approval so a read-only folder is
        # caught here, not as a failure on every move after the user approves.
        if moves and not deps.file_ops.is_writable(folder):
            warnings.insert(0, (
                f"'{folder}' is read-only — approving will fail every move. "
                "Grant your user Modify permission on the folder, or organize a "
                "folder you own."
            ))

        needs_review = sum(1 for m in review if m.status == "review")
        if needs_review:
            warnings.append(
                f"{needs_review} file(s) had weak evidence and were left in place "
                "for review rather than moved."
            )

        # ── Completeness guarantee ────────────────────────────────────────
        # Every scanned file must end in exactly one controlled state: planned
        # for a move, or recorded in the review lane. Anything else means a file
        # fell out of the pipeline silently, which is the failure mode this
        # whole accounting exists to make impossible. Files unaccounted for are
        # ADDED to the review lane rather than merely counted, so the plan the
        # user approves genuinely covers everything that was scanned.
        accounted = {_norm(m.src) for m in moves} | {_norm(m.src) for m in review}
        scanned = {_norm(p.path): p for p in profiles} or {
            _norm(f): None for f in state.get("discovered_files", [])
        }
        orphans = [key for key in scanned if key not in accounted]
        if orphans:
            logger.error(
                "plan_moves: %d scanned file(s) reached no terminal state; "
                "recording them as unaccounted.", len(orphans),
            )
            warnings.append(
                f"{len(orphans)} file(s) could not be accounted for during planning "
                "and were left untouched. This is a defect; please report it."
            )
            for key in orphans:
                profile = scanned.get(key)
                source = profile.path if profile is not None else Path(key)
                review.append(Move(
                    src=source, dst=source,
                    reason="Unaccounted for during planning; left untouched.",
                    status="failed", job_id=job_by_path.get(key),
                    category=None, confidence="unknown",
                ))

        logger.info(
            "plan_moves: %d scanned -> %d move(s) + %d left in place",
            len(scanned), len(moves), len(review),
        )
        return {"moves": moves, "review": review, "warnings": warnings}

    return _node


def _same_category(current_folder: str, proposed: str) -> bool:
    """Is the file already filed somewhere that satisfies the proposal?

    True when the proposed path is the folder the file is in, or an ancestor of
    it -- a file in ``AI/Computer Vision/YOLO`` proposed for ``AI/Computer
    Vision`` is already filed well enough, and pulling it up a level would
    destroy a distinction the user made deliberately.

    Compared level by level on the normalised key, so spelling and pluralisation
    differences do not read as a different folder.
    """
    current_parts = [comparison_key(p) for p in current_folder.split("/") if p]
    proposed_parts = [comparison_key(p) for p in proposed.split("/") if p]
    if not proposed_parts or len(proposed_parts) > len(current_parts):
        return False
    return current_parts[: len(proposed_parts)] == proposed_parts


def _scanned_sources(state: OrganizationState) -> set[str]:
    """Canonical paths of the files the scan found -- the only movable set.

    Falls back to the raw discovered_files when profiling produced nothing, so
    the gate never silently degrades to "no allow-list" (which would accept any
    in-scope path) just because metadata lookup failed.
    """
    profiles = state.get("file_profiles", [])
    if profiles:
        return {canonical(p.path) for p in profiles}
    return {canonical(f) for f in state.get("discovered_files", [])}


def _dedupe(deps, dst: Path, planned: set[str]) -> Path:
    """Resolve against both on-disk and already-planned destinations."""
    dst = deps.file_ops.unique_destination(dst)
    while _norm(dst) in planned:
        dst = dst.parent / f"{dst.stem} (dup){dst.suffix}"
        dst = deps.file_ops.unique_destination(dst)
    return dst


# ── human_approval (the interrupt gate) ─────────────────────────────────────


def human_approval(deps: "AgentDeps") -> Node:
    """Pause the graph and surface the plan; resume carries the human's decision."""

    def _node(state: OrganizationState) -> dict:
        payload = {
            "moves": [
                {"src": str(m.src), "dst": str(m.dst), "reason": m.reason,
                 "category": m.category, "confidence": m.confidence}
                for m in state.get("moves", [])
            ],
            # Surfaced at the gate, not just logged: "we are moving 40 of your
            # 400 files and here is why the other 360 stayed" is the sentence
            # that makes an approval an informed one.
            "review": [
                {"src": str(m.src), "dst": str(m.dst), "reason": m.reason,
                 "category": m.category, "confidence": m.confidence,
                 "status": m.status}
                for m in state.get("review", [])
            ],
            "warnings": state.get("warnings", []),
        }
        decision = interrupt(payload)  # returns whatever execute() resumes with
        return {"approval": decision if isinstance(decision, dict) else {"status": "rejected"}}

    return _node


# ── execute_moves (mutating; best-effort; journaled) ────────────────────────


def execute_moves(deps: "AgentDeps") -> Node:
    """Apply approved moves, journaling each BEFORE it happens (for undo)."""

    def _node(state: OrganizationState) -> dict:
        journal: list[Move] = []
        log: list[str] = []
        # Re-validated here even though plan_moves already did, because this is
        # the last instruction before the filesystem changes. The plan travelled
        # through a checkpoint and a human-approval interrupt to get here, so
        # "it was safe when we planned it" is an assumption, not a fact. The
        # check is pure and cheap; re-running it costs nothing and removes the
        # need to trust everything in between.
        folder = Path(state["folder_path"]).resolve()
        allowed_sources = _scanned_sources(state)
        for move in state.get("moves", []):
            reason = validate_move(folder, move.src, move.dst, allowed_sources)
            if reason is not None:
                move.status = "failed"
                move.error = f"blocked by safety check: {reason}"
                log.append(f"BLOCKED {move.src.name}: {reason}")
                logger.warning(
                    "Refused unsafe move %s -> %s (%s)", move.src, move.dst, reason
                )
                continue
            try:
                deps.file_ops.ensure_dir(move.dst.parent)
                deps.file_ops.move(move.src, move.dst)
                move.status = "done"
                # Journal the REVERSE move so undo just replays it.
                journal.append(Move(src=move.dst, dst=move.src, reason="undo",
                                    job_id=move.job_id))
                _sync_metadata_path(deps, move)
                log.append(f"moved {move.src.name} -> {move.dst}")
            except Exception as exc:  # noqa: BLE001 - one failure never aborts the run
                move.status = "failed"
                move.error = f"{type(exc).__name__}: {exc}"
                log.append(f"FAILED {move.src.name}: {move.error}")
                logger.warning("Move failed: %s -> %s (%s)", move.src, move.dst, exc)
        # Return the mutated moves so the checkpointed state carries their final
        # status (LangGraph persists only what a node returns, not in-place edits).
        return {"moves": state.get("moves", []), "undo_journal": journal,
                "execution_log": log}

    return _node


def _sync_metadata_path(deps: "AgentDeps", move: Move) -> None:
    """Phase 7: keep metadata.path correct after a move. Best-effort."""
    if deps.metadata_db is None or not move.job_id:
        return
    try:
        deps.metadata_db.update_path(move.job_id, str(move.dst))
    except Exception:  # noqa: BLE001 - path sync must never fail a completed move
        logger.warning("metadata.path update failed for %s", move.job_id, exc_info=True)


# ── summarize ───────────────────────────────────────────────────────────────


def summarize(deps: "AgentDeps") -> Node:
    """Human-readable wrap-up of the run."""

    def _node(state: OrganizationState) -> dict:
        moves = state.get("moves", [])
        done = sum(1 for m in moves if m.status == "done")
        failed = sum(1 for m in moves if m.status == "failed")
        approval = (state.get("approval") or {}).get("status", "n/a")
        text = (f"Organization {approval}: {done} moved, {failed} failed, "
                f"{len(state.get('warnings', []))} warning(s).")
        return {"execution_log": [*state.get("execution_log", []), text]}

    return _node

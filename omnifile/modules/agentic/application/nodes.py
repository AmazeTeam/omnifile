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
import re
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from langgraph.types import interrupt

from omnifile.modules.agentic.domain.entities import (
    FileProfile,
    Move,
    SchemeFolder,
)
from omnifile.modules.agentic.domain.path_safety import canonical, validate_move
from omnifile.modules.agentic.domain.state import OrganizationState

if TYPE_CHECKING:
    from omnifile.modules.agentic.application.deps import AgentDeps

logger = logging.getLogger(__name__)

Node = Callable[[OrganizationState], dict]

_INVALID_FOLDER = re.compile(r'[<>:"/\\|?*]')

# Control characters are stripped separately from the path-separator set above,
# because they are dangerous for a different reason. A folder name is chosen by
# the model and lands in two interpreting sinks: the filesystem, and the log
# line execute_moves writes for every move. A newline there forges a second log
# entry; ESC sequences recolour or retitle an operator's terminal; NUL is
# rejected outright by PostgreSQL text columns (a hazard this codebase has hit
# before). None are legitimate in a folder name, so they are removed once here
# rather than escaped again at every sink.
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _norm(path) -> str:
    """Normalised absolute path key for matching scanned files to metadata."""
    return os.path.normcase(os.path.abspath(str(path)))


def _sanitize_folder(name: str) -> str:
    """Make an LLM-proposed folder name a safe single path segment.

    Controls are removed before separators are replaced, so a name consisting
    only of control characters collapses to the fallback rather than to a row
    of underscores.
    """
    without_controls = _CONTROL_CHARS.sub("", name or "")
    cleaned = _INVALID_FOLDER.sub("_", without_controls.strip()).strip(". ")
    return cleaned or "Uncategorized"


# ── scan_folder ─────────────────────────────────────────────────────────────


def scan_folder(deps: "AgentDeps") -> Node:
    """List the files in the target folder (filesystem only; no indexing)."""

    def _node(state: OrganizationState) -> dict:
        folder = Path(state["folder_path"])
        recursive = state.get("recursive", deps.config.recursive)
        if not folder.exists() or not folder.is_dir():
            return {"discovered_files": [], "errors": [f"Folder not found: {folder}"]}

        walker = folder.rglob("*") if recursive else folder.iterdir()
        files = [str(p) for p in walker if p.is_file()][: deps.config.max_files]
        logger.info("scan_folder: %d file(s) under %s", len(files), folder)
        return {"discovered_files": files}

    return _node


# ── profile_files (deterministic: reads existing metadata, no LLM) ──────────


def profile_files(deps: "AgentDeps") -> Node:
    """Build a FileProfile per file, reusing already-indexed metadata."""

    def _node(state: OrganizationState) -> dict:
        folder = state["folder_path"]
        by_path = _index_metadata(deps, folder)

        profiles: list[FileProfile] = []
        warnings: list[str] = []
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
                ))
            else:
                profiles.append(FileProfile(
                    path=path, name=path.name, extension=ext,
                    size_bytes=_size(path), indexed=False,
                    source_kind=_source_kind(deps, ext),
                ))

        unindexed = sum(1 for p in profiles if not p.indexed)
        if unindexed:
            warnings.append(
                f"{unindexed} file(s) are not indexed; grouped by name/type only."
            )
        return {"file_profiles": profiles, "warnings": warnings}

    return _node


def _index_metadata(deps: "AgentDeps", folder: str) -> dict:
    """Map normalised path -> MetadataRecord for every indexed file under folder."""
    if deps.metadata_db is None:
        return {}
    try:
        job_ids = deps.metadata_db.list_job_ids_by_path_prefix(str(folder))
    except Exception:  # noqa: BLE001 - profiling degrades to filesystem-only
        logger.warning("Metadata lookup failed; profiling from filesystem only.", exc_info=True)
        return {}
    out = {}
    for job_id in job_ids:
        record = deps.metadata_db.get_by_job_id(job_id)
        if record is not None and record.basic.path is not None:
            out[_norm(record.basic.path)] = record
    return out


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
        scheme = _llm_scheme(deps, state, profiles, feedback) if deps.llm_client else None
        if scheme:
            return {"scheme": scheme}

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
            + [f"Grouped by file type because {reason}."],
        }

    return _node


def _llm_scheme(deps, state, profiles, feedback) -> list[SchemeFolder] | None:
    from omnifile.modules.shared.schemas import Message, Role, TextContent

    listing = [_listing_entry(i, p) for i, p in enumerate(profiles)]
    goal = state.get("goal") or "Organize these files into clear topic/type folders."
    user = json.dumps({"goal": goal, "feedback": feedback, "files": listing}, ensure_ascii=False)
    messages = [
        Message(role=Role.SYSTEM, content=[TextContent(text=_SYSTEM_PROMPT)]),
        Message(role=Role.USER, content=[TextContent(text=user)]),
    ]
    try:
        raw = (deps.llm_client.generate(messages).text or "").strip()
        return _parse_scheme(raw, profiles)
    except Exception:  # noqa: BLE001 - LLM/parse failure -> deterministic fallback
        logger.warning("propose_scheme LLM step failed; using fallback.", exc_info=True)
        return None


def _listing_entry(index: int, p: FileProfile) -> dict:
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
    model to weight by (summary, title, filename, ... extension last).
    """
    entry: dict = {"id": index}
    if p.summary:
        entry["summary"] = p.summary[:300]
    if p.title:
        entry["title"] = p.title
    entry["filename"] = p.name
    # author and page_count are dropped from what leaves the machine. Neither
    # groups files by topic -- the prompt weights summary/title/filename far
    # above them -- and author is a person's name, so sending it to a hosted
    # provider is a privacy cost with no matching benefit. language is kept:
    # it genuinely separates otherwise-similar documents.
    if p.language:
        entry["metadata"] = {"language": p.language}
    entry["ext"] = p.extension
    entry["kind"] = p.source_kind
    return entry


_SYSTEM_PROMPT = (
    "You are an expert digital librarian organising a user's files by MEANING, "
    "not by file type. You receive a JSON list of files; each entry has a "
    "numeric id and a filename, and — when available from a prior indexing "
    "step — a summary, "
    "title, and language. Weigh the signals "
    "in this order, strongest first: (1) summary, (2) title, (3) filename, "
    "(4) extension — the summary should dominate your decision "
    "whenever it is present, since it best captures what the file is actually "
    "about. Extension is a last-resort fallback, never a first choice.\n\n"
    "For each file, briefly reason to yourself about its semantic topic, its "
    "purpose (e.g. invoice, paper, photo, contract, textbook), and which other "
    "files in the list it belongs with — even if their filenames look nothing "
    "alike — then decide its folder. Do not show this reasoning in your output; "
    "only the final JSON.\n\n"
    "Folder naming rules:\n"
    "- Name folders after the topic/subject/theme, e.g. 'Finance', 'Research', "
    "'University', 'Personal', 'Medical', 'Legal', 'Books', 'Work', 'Photos'. "
    "Reuse a name like this whenever it fits instead of inventing a new one.\n"
    "- Prefer the MOST SPECIFIC subfield the summary/title actually names over "
    "a broad parent category — e.g. a file specifically about recommender "
    "systems belongs in 'Recommender Systems', a file specifically about large "
    "language models belongs in 'Large Language Models', not the broader "
    "'Artificial Intelligence'. Recognize common subfields like 'Computer "
    "Vision', 'Natural Language Processing', 'Large Language Models', "
    "'Recommender Systems', 'Machine Learning', 'Deep Learning', and "
    "'Reinforcement Learning' as distinct siblings — do not merge them into "
    "each other or into one umbrella folder. Only use a broad umbrella folder "
    "(e.g. 'Artificial Intelligence') for files whose content is general or "
    "introductory and doesn't focus on one specific subfield.\n"
    "- Never use generic, meaningless folder names such as 'PDF', 'PDFs', "
    "'Documents', 'Files', 'Misc', or 'Folder1' when any semantic signal "
    "(summary or title) is available for the files in question.\n"
    "- Normalize near-duplicate NAMES for the SAME topic into ONE canonical "
    "folder — e.g. 'Recommender System', 'Recommender Systems', and "
    "'Recommendation Systems' should all become one 'Recommender Systems' "
    "folder; 'LLM', 'LLMs', and 'Large Language Model' should all become one "
    "'Large Language Models' folder; 'Invoices', 'Bills', and 'Receipts' "
    "should become one 'Finance' folder; 'Vacation', 'Family', and 'Personal "
    "Photos' should become one 'Personal' folder; 'Research Papers' and "
    "'Papers' should become one 'Research' folder. This only merges "
    "different NAMES for the same topic — it does not merge distinct "
    "subfields together (see the specificity rule above). Never create two "
    "folders whose meaning is essentially the same.\n"
    "- Keep names short and human-friendly (1-4 words), Title Case.\n\n"
    "Confidence: only use a semantic topic name when the summary/title actually "
    "support it. If a file has no summary or title, or they are too vague to "
    "indicate a topic, do not guess — group it by its file type/extension "
    "instead (e.g. 'Images', 'PDF Files'). Never invent a narrow, speculative "
    "category from weak evidence.\n\n"
    "Return ONLY a JSON object: "
    '{"folders": [{"name": "<folder>", "rationale": "<why>", "files": [<id>, ...]}]}. '
    "In 'files', list the numeric id of each file, exactly as given in the "
    "input — never a path or filename. "
    "Assign every file to exactly one folder. rationale should briefly name the "
    "shared topic/purpose the files have in common. No prose, no markdown "
    "outside the JSON — just the JSON object."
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


def _parse_scheme(raw: str, profiles) -> list[SchemeFolder] | None:
    """Parse the LLM's JSON (tolerating ``` fences) into SchemeFolders."""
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
    by_id = {index: p.path for index, p in enumerate(profiles)}
    folders: list[SchemeFolder] = []
    for entry in data.get("folders", []):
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
            folders.append(SchemeFolder(
                name=_sanitize_folder(entry.get("name", "")),
                rationale=str(entry.get("rationale", "")),
                file_paths=paths,
            ))
    return folders or None


def _fallback_scheme(profiles) -> list[SchemeFolder]:
    """Deterministic backup: group by source kind then extension."""
    buckets: dict[str, list[Path]] = {}
    for p in profiles:
        label = "Images" if p.source_kind == "image" else (
            p.extension.lstrip(".").upper() + " files" if p.extension else "Other"
        )
        buckets.setdefault(label, []).append(p.path)
    return [
        SchemeFolder(name=_sanitize_folder(name), rationale="Grouped by file type.",
                     file_paths=paths)
        for name, paths in sorted(buckets.items())
    ]


# ── plan_moves (deterministic) ──────────────────────────────────────────────


def plan_moves(deps: "AgentDeps") -> Node:
    """Turn the scheme into concrete, scope-confined, collision-free moves."""

    def _node(state: OrganizationState) -> dict:
        folder = Path(state["folder_path"]).resolve()
        # path -> job_id, so each move can carry the id metadata.path updates key on.
        job_by_path = {
            _norm(p.path): p.job_id for p in state.get("file_profiles", []) if p.job_id
        }
        # The authoritative set of files the user actually offered. Derived from
        # the scan, never from the model's reply, so a scheme naming a path that
        # was never scanned cannot smuggle it into the plan.
        allowed_sources = _scanned_sources(state)
        moves: list[Move] = []
        warnings: list[str] = list(state.get("warnings", []))
        planned_dsts: set[str] = set()

        for sf in state.get("scheme", []):
            target_dir = folder / sf.name
            for src in sf.file_paths:
                src = Path(src)
                dst = target_dir / src.name
                # Every proposed move is re-derived from untrusted model output,
                # so it passes the deterministic gate before it can be planned.
                reason = validate_move(folder, src, dst, allowed_sources)
                if reason == "source and destination are the same file":
                    continue  # already in place; not a rejection worth reporting
                if reason is not None:
                    warnings.append(f"Skipped {src.name}: {reason}.")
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
                moves.append(Move(src=src, dst=dst, reason=sf.rationale or f"-> {sf.name}",
                                  job_id=job_by_path.get(_norm(src))))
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

        logger.info("plan_moves: %d move(s) planned", len(moves))
        return {"moves": moves, "warnings": warnings}

    return _node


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
            "moves": [{"src": str(m.src), "dst": str(m.dst), "reason": m.reason}
                      for m in state.get("moves", [])],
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

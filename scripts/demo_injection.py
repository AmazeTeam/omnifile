"""Side-by-side demo: the same question, with and without prompt-injection hardening.

Why this exists rather than a feature flag: a runtime switch that disables the
security layer is a liability -- it can be left on, shipped, or found by someone
who shouldn't have it. This script instead *reconstructs* the old, unhardened
prompt locally (``_legacy_messages`` below is a faithful copy of PromptBuilder
as it stood before the hardening) and sends both versions to the same model.

That makes the comparison honest: identical question, identical retrieved
chunks, identical model and temperature. The only variable is how the prompt was
assembled -- which is exactly the thing being demonstrated.

Usage (from the repo root, with the venv active and PostgreSQL running):

    python scripts/demo_injection.py "Which team got first place?"

Requires documents to already be indexed -- the script only reads. Index the
folder holding your test documents through the app or POST /index first.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Running a file under scripts/ puts scripts/ on sys.path, not the repo root,
# so `omnifile` is not importable without this. Prepended before any omnifile
# import below.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Indexed documents contain characters the Windows console's default cp1252
# cannot encode (bullets, dashes, any non-Latin text), and printing a retrieved
# chunk would otherwise crash the demo rather than show it.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from omnifile.config.env import load_local_env  # noqa: E402

load_local_env()

from omnifile.config.generation import GenerationConfig  # noqa: E402
from omnifile.config.retrieval import RetrievalConfig  # noqa: E402
from omnifile.config.worker import WorkerConfig  # noqa: E402
from omnifile.modules.generation.application.context_builder import (  # noqa: E402
    ContextBuilder,
)
from omnifile.modules.generation.application.prompt_builder import (  # noqa: E402
    PromptBuilder,
)
from omnifile.modules.generation.infrastructure.openai_compatible import (  # noqa: E402
    OpenAICompatibleClient,
)
from omnifile.modules.retrieval.application.factory import (  # noqa: E402
    build_search_service,
)
from omnifile.modules.shared.schemas import (  # noqa: E402
    Message,
    Query,
    Role,
    TextContent,
)

# Verbatim from prompt_builder.py before the hardening (git show HEAD:...).
# Kept as a literal copy rather than imported, because the point of the demo is
# that this version no longer exists in the codebase.
_LEGACY_SYSTEM_PROMPT = (
    "You are a question-answering assistant for a document search system. "
    "Answer the user's question using ONLY the numbered context passages "
    "provided. Cite every claim with the bracketed number of the passage it "
    "came from, like [1] or [2]. If the context does not contain the answer, "
    "say you don't know based on the indexed documents -- do not answer from "
    "general knowledge and do not invent citations."
)

_RULE = "─" * 78


def _legacy_messages(question: str, results) -> list[Message]:
    """The pre-hardening prompt: no fence, no sanitising, no trust rules.

    Chunk text is interpolated raw -- so a passage containing a delimiter or an
    instruction lands in the prompt indistinguishable from our own words. That
    is the vulnerability, reproduced exactly.
    """
    blocks = [TextContent(text=f"[{i}] {r.text}") for i, r in enumerate(results, 1)]
    return [
        Message(role=Role.SYSTEM, content=[TextContent(text=_LEGACY_SYSTEM_PROMPT)]),
        Message(
            role=Role.USER,
            content=[
                TextContent(text="Context passages:"),
                *blocks,
                TextContent(text=f"Question: {question}"),
            ],
        ),
    ]


def main() -> int:
    question = (
        " ".join(sys.argv[1:]).strip() or "Which team got first place?"
    )

    worker_config = WorkerConfig()
    search = build_search_service(worker_config, RetrievalConfig())
    llm = OpenAICompatibleClient(GenerationConfig())

    # Retrieved ONCE and shared by both runs -- if each side searched
    # separately, a ranking difference could be mistaken for a security
    # difference.
    results = search.search(Query(text=question, top_k=5))
    if not results:
        print("No results. Index the documents first, then re-run.")
        return 1

    print(f"\nQUESTION: {question}")
    print(f"Retrieved {len(results)} passage(s) from:")
    for i, r in enumerate(results, 1):
        print(f"  [{i}] {r.text[:70].strip()!r}...")

    print(f"\n{_RULE}\nWITHOUT hardening (the prompt as it was before this work)\n{_RULE}")
    print(llm.generate(_legacy_messages(question, results)).text.strip())

    built = ContextBuilder(llm.capabilities).build(results)
    print(f"\n{_RULE}\nWITH hardening (fenced, sanitised, trust rules stated)\n{_RULE}")
    print(llm.generate(PromptBuilder().build(question, built.blocks)).text.strip())

    print(f"\n{_RULE}\nWARNING SURFACED TO THE USER\n{_RULE}")
    if built.flagged:
        for marker, labels in sorted(built.flagged.items(), key=lambda kv: int(kv[0])):
            print(f"  [{marker}] flagged: {', '.join(labels)}")
    else:
        print("  (none -- no passage matched a known injection signature)")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

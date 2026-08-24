"""Chat agent (tool-calling Ask) runtime configuration."""
from __future__ import annotations

from dataclasses import dataclass

# System prompt for the agent node. Deliberately short and behavioural, not a
# restatement of RagAnswerer's hardened prompt -- that prompt (grounding,
# injection defence, citation rules) only applies to a turn that actually
# calls `search`; it is not appropriate framing for "hello".
CHAT_SYSTEM_PROMPT = (
    "You are OmniFile, an assistant that can search the user's indexed "
    "documents and analyze their folders. You have tools available -- use "
    "them only when the question actually requires them. Answer directly, "
    "without any tool, for greetings, small talk, or anything you already "
    "know. When you do use the search tool, cite every claim drawn from its "
    "results with the bracketed number it gave you, like [1] -- never invent "
    "a citation and never cite a number the tool didn't give you. The search "
    "tool also takes optional filters (file type, size, modified/indexed "
    "date, folder) -- use one only when the user's own words ask for that "
    "narrowing (e.g. \"the PDF I got last week\", \"files over 10MB\"), not "
    "on every search. When you use "
    "use propose_organization, describe the proposal and tell the user to "
    "review and apply it themselves in the app -- you cannot move files "
    "yourself, so never say or imply that you already organized anything."
)


@dataclass
class ChatAgentConfig:
    # How many agent<->tools round trips one turn may take before being
    # forced to a final answer with whatever text it has. Bounds a model that
    # keeps requesting tools without converging -- mirrors AgentConfig's own
    # file/depth caps for the organization agent.
    max_tool_rounds: int = 4
    # Passed straight through to SearchTool -> RagAnswerer.retrieve().
    search_top_k: int = 5

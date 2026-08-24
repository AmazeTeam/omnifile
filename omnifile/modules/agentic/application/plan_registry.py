"""PlanRegistry: pending organization plans, held between analysis and apply.

Promoted out of ``apps/api/routes/organize.py``, where this was a
module-private ``OrderedDict`` (``_plans``/``_remember``/``_pending``) only the
"Organize" button's own route could see. Once a plan can also be produced by
the chat agent's ``propose_organization`` tool (see
modules/agentic/tools/propose_organization_tool.py), both callers need to
read and write the *same* registry, or a plan proposed in chat could never be
applied through ``POST /organize/apply`` -- see
docs/agentic/chat_agent_interfaces.md §8, Change 1.

Behavior is unchanged from the original: bounded, oldest-evicted-first, a
missing/evicted id is the caller's problem to detect (``get`` returns
``None``, same as the dict lookup it replaces) -- this class does not decide
what to do about that, the caller (a route today, a tool tomorrow) does.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.modules.agentic.contracts.organization_agent import IOrganizationAgent
    from omnifile.modules.agentic.domain.entities import ExecutionReport, Plan

# How many analysed-but-not-yet-applied plans to keep. Each holds the agent
# and its profiles, so this is bounded rather than left to grow: a user who
# proposes organization repeatedly without ever applying would otherwise pin
# every one of those graphs in memory for the life of the process.
_MAX_PENDING_PLANS = 8


class PendingPlan:
    """One analysed plan, kept alive so it can be approved and then undone."""

    def __init__(self, agent: "IOrganizationAgent", plan: "Plan") -> None:
        self.agent = agent
        self.plan = plan
        self.report: "ExecutionReport | None" = None


class PlanRegistry:
    def __init__(self, max_pending: int = _MAX_PENDING_PLANS) -> None:
        self._plans: "OrderedDict[str, PendingPlan]" = OrderedDict()
        self._max_pending = max_pending

    def remember(self, plan_id: str, agent: "IOrganizationAgent", plan: "Plan") -> None:
        self._plans[plan_id] = PendingPlan(agent, plan)
        while len(self._plans) > self._max_pending:
            self._plans.popitem(last=False)

    def get(self, plan_id: str) -> "PendingPlan | None":
        return self._plans.get(plan_id)


# Process-wide singleton. A plan lives in memory for the life of the backend
# process regardless of which caller (the /organize route or the chat agent's
# propose_organization tool) produced it -- same lifetime the original
# module-level dict already had, just importable from more than one place now.
default_registry = PlanRegistry()

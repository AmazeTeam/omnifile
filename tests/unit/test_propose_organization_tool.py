"""ProposeOrganizationTool: the chat agent's read-only path into Organization.

Verifies it wraps IOrganizationAgent.plan() faithfully, never calls
execute() (there is no way for it to -- the fake below doesn't even define
one meaningfully), and registers the plan into the shared PlanRegistry under
the planId it hands back, so POST /organize/apply can find it later."""
from __future__ import annotations

from pathlib import Path

from omnifile.modules.agentic.application.plan_registry import PlanRegistry
from omnifile.modules.agentic.contracts.organization_agent import IOrganizationAgent
from omnifile.modules.agentic.domain.entities import ApprovalDecision, ExecutionReport, Plan, SchemeFolder
from omnifile.modules.agentic.tools.propose_organization_tool import ProposeOrganizationTool


class _FakeOrganizationAgent(IOrganizationAgent):
    """Scripted plan(); execute()/undo() would raise -- this tool must never call them."""

    def __init__(self, plan: Plan) -> None:
        self._plan = plan
        self.plan_calls: list[tuple] = []

    def plan(self, folder: Path, goal=None, recursive=None) -> Plan:
        self.plan_calls.append((folder, goal, recursive))
        return self._plan

    def execute(self, plan, decision: ApprovalDecision) -> ExecutionReport:
        raise AssertionError("propose_organization must never execute a plan")

    def undo(self, report: ExecutionReport) -> ExecutionReport:
        raise AssertionError("propose_organization must never undo a plan")


def _scheme() -> list[SchemeFolder]:
    return [
        SchemeFolder(name="Invoices", rationale="Financial documents", file_paths=[Path("a.pdf"), Path("b.pdf")]),
        SchemeFolder(name="Photos", rationale="Image files", file_paths=[Path("c.png")]),
    ]


def test_run_registers_the_plan_and_never_executes(tmp_path):
    plan = Plan(folder=tmp_path, goal=None, scheme=_scheme(), moves=[], review=[])
    fake_agent = _FakeOrganizationAgent(plan)
    registry = PlanRegistry()
    tool = ProposeOrganizationTool(lambda: fake_agent, registry)

    result = tool.run(folder=str(tmp_path))

    plan_id = result.payload["planId"]
    assert registry.get(plan_id) is not None
    assert registry.get(plan_id).plan is plan
    assert registry.get(plan_id).report is None  # nothing executed


def test_run_content_describes_the_proposal_without_claiming_to_have_applied_it(tmp_path):
    plan = Plan(folder=tmp_path, goal=None, scheme=_scheme(), moves=[1, 2], review=[])
    tool = ProposeOrganizationTool(lambda: _FakeOrganizationAgent(plan), PlanRegistry())

    result = tool.run(folder=str(tmp_path))

    assert "Invoices" in result.content
    assert "Photos" in result.content
    assert "you cannot" in result.content.lower() or "cannot do it for them" in result.content.lower()


def test_run_payload_carries_folder_summaries_and_counts(tmp_path):
    plan = Plan(folder=tmp_path, goal=None, scheme=_scheme(), moves=[1, 2, 3], review=[1])
    tool = ProposeOrganizationTool(lambda: _FakeOrganizationAgent(plan), PlanRegistry())

    result = tool.run(folder=str(tmp_path))

    assert result.payload["kind"] == "organization_plan"
    assert result.payload["movesCount"] == 3
    assert result.payload["reviewCount"] == 1
    assert {f["name"] for f in result.payload["folders"]} == {"Invoices", "Photos"}


def test_run_on_a_nonexistent_folder_never_builds_an_agent():
    built = []

    def _factory():
        built.append(1)
        return _FakeOrganizationAgent(Plan(folder=Path("x"), goal=None))

    tool = ProposeOrganizationTool(_factory, PlanRegistry())
    result = tool.run(folder="Z:/definitely/not/a/real/path")

    assert built == []
    assert result.payload is None
    assert "not a folder" in result.content


def test_recursive_flag_is_forwarded(tmp_path):
    plan = Plan(folder=tmp_path, goal=None)
    fake_agent = _FakeOrganizationAgent(plan)
    tool = ProposeOrganizationTool(lambda: fake_agent, PlanRegistry())

    tool.run(folder=str(tmp_path), recursive=True)

    assert fake_agent.plan_calls[0][2] is True


def test_definition_matches_the_shape_the_llm_needs():
    tool = ProposeOrganizationTool(lambda: None, PlanRegistry())
    definition = tool.definition()
    assert definition.name == "propose_organization"
    assert "folder" in definition.parameters["properties"]

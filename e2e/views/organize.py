"""Organize view — dry-run a folder organization, approve, execute, undo.

Thin client over IOrganizationAgent: plan() proposes moves (touching nothing),
the human approves, execute() moves, undo() restores. The approval gate lives
between plan and execute and cannot be skipped.
"""
from __future__ import annotations

import traceback
from pathlib import Path

import streamlit as st

from omnifile.modules.agentic.domain.entities import ApprovalDecision

from e2e.lib import components as C
from e2e.lib import runstate


def _reset() -> None:
    for key in ("org_plan", "org_report"):
        st.session_state.pop(key, None)


def render(components: dict) -> None:
    st.markdown("## 🗂 Organize")
    st.caption("Propose a folder layout, review it, then approve — nothing moves until you do.")

    col_path, col_opt = st.columns([3, 1])
    folder_input = col_path.text_input(
        "Folder to organize", value=st.session_state.get("org_folder", ""),
        placeholder=r"F:\omnifile\demo_docs",
    )
    goal = col_opt.text_input("Goal (optional)", placeholder="by topic / by type")

    if st.button("🔍 Plan organization", type="primary", disabled=runstate.is_indexing()):
        st.session_state.org_folder = folder_input
        _reset()
        folder = Path(folder_input.strip().strip('"'))
        if not folder.exists() or not folder.is_dir():
            st.error(f"Folder not found: {folder}")
        else:
            try:
                with st.spinner("Scanning, profiling, and proposing a layout…"):
                    agent = C.get_organization_agent(components)
                    st.session_state.org_plan = agent.plan(folder, goal=goal or None)
            except Exception as exc:  # noqa: BLE001
                st.error("Planning failed.")
                st.code("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))

    plan = st.session_state.get("org_plan")
    if plan is not None:
        _render_plan(plan)
        _render_decision(components, plan)

    report = st.session_state.get("org_report")
    if report is not None:
        _render_report(components, report)


def _render_plan(plan) -> None:
    if plan.warnings:
        for w in plan.warnings:
            st.warning(w)
    if not plan.moves:
        st.info("Nothing to reorganize — the folder already looks tidy (or is empty).")
        return

    st.markdown(f"### Proposed layout · {len(plan.moves)} move(s)")
    for folder in plan.scheme:
        members = [m for m in plan.moves if str(m.dst.parent).endswith(folder.name)]
        if not members:
            continue
        with st.expander(f"📁 {folder.name} — {len(members)} file(s)", expanded=True):
            st.caption(folder.rationale)
            for m in members:
                st.markdown(f"- `{m.src.name}` → **{folder.name}/**")


def _render_decision(components: dict, plan) -> None:
    if not plan.moves:
        return
    st.divider()
    c1, c2 = st.columns(2)
    if c1.button("✅ Approve & move", type="primary", use_container_width=True):
        _execute(components, plan, "approved")
    if c2.button("🚫 Reject", use_container_width=True):
        _execute(components, plan, "rejected")


def _execute(components: dict, plan, status: str) -> None:
    try:
        with st.spinner("Applying…" if status == "approved" else "Discarding…"):
            agent = C.get_organization_agent(components)
            st.session_state.org_report = agent.execute(plan, ApprovalDecision(status=status))
        st.rerun()
    except Exception as exc:  # noqa: BLE001
        st.error("Execution failed.")
        st.code("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))


def _render_report(components: dict, report) -> None:
    st.divider()
    if report.moved:
        st.success(f"✅ Moved {len(report.moved)} file(s). {report.summary}")
    else:
        st.info(report.summary or "No changes made.")
    if report.failed:
        st.warning(f"{len(report.failed)} move(s) failed.")
        for m in report.failed:
            st.markdown(f"- `{m.src.name}` — {m.error}")

    if report.undo_journal and st.button("↩️ Undo everything"):
        try:
            agent = C.get_organization_agent(components)
            undo = agent.undo(report)
            st.session_state.org_report = None
            st.session_state.org_plan = None
            st.success(undo.summary)
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.error("Undo failed.")
            st.code("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))

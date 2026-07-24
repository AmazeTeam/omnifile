"""
OmniFile testing UI (Streamlit) — everything from the browser, no terminal.

Pages: Search (index a folder + hybrid search), Ask (LLM answers over the folder),
Benchmark (BEIR index/score — evaluation only), Settings (LLM provider/model).

TEMPORARY testing/demo tool. A thin client over the real factories; holds no
indexing/retrieval/generation logic of its own.

Launch:  pip install -e ".[dev,demo,eval]"  then  streamlit run e2e/app.py
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

# Make the repo importable when Streamlit launches this file directly.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st

from omnifile.config.env import load_local_env

load_local_env()

from e2e.lib import components as C  # noqa: E402
from e2e.lib.logbuf import clear, install_log_handler, logs  # noqa: E402
from e2e.lib.styling import CSS  # noqa: E402
from e2e.views import ask, benchmark, images, organize, search, settings  # noqa: E402

st.set_page_config(page_title="OmniFile", page_icon="🔎", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)
install_log_handler()
C.init_settings()

for key, default in {
    "search_service": None, "answer_service": None, "results": None,
    "index_summary": None, "search_time": 0.0, "notice": None,
}.items():
    st.session_state.setdefault(key, default)

st.markdown(
    '<div class="of-hero"><h1>🔎 OmniFile</h1>'
    '<p>Index · Search · Ask · Benchmark — testing console</p></div>',
    unsafe_allow_html=True,
)

# ── Boot the PRODUCT components (shared across Search/Ask/Benchmark) ───────
try:
    components = C.get_product_components()
    boot_error = None
except Exception as exc:  # noqa: BLE001
    components, boot_error = None, exc

# ── Global status strip ───────────────────────────────────────────────────
llm = C.llm_status()
if components is not None:
    stats = C.index_stats(components)
    st.markdown(
        f'<div class="of-status">Stores: <b>OK</b> · model '
        f'<b>{components["config"].embedding_model_name.split("/")[-1]}</b> · '
        f'docs <b>{stats["documents"]}</b> · chunks <b>{stats["chunks"]}</b> · '
        f'vectors <b>{stats["vectors"]}</b> &nbsp;|&nbsp; LLM: '
        f'<b>{llm["provider"]}</b> ({llm["model"]}) — {llm["detail"]}</div>',
        unsafe_allow_html=True,
    )
else:
    st.markdown(
        f'<div class="of-status">Stores: <b>UNAVAILABLE</b> &nbsp;|&nbsp; LLM: '
        f'<b>{llm["provider"]}</b> — {llm["detail"]}</div>',
        unsafe_allow_html=True,
    )

# ── Navigation ────────────────────────────────────────────────────────────
page = st.radio("Navigate", ["Search", "Ask", "Images", "Organize", "Benchmark", "Settings"],
                horizontal=True, label_visibility="collapsed", key="nav")
st.divider()

VIEWS = {"Search": search, "Ask": ask, "Images": images, "Organize": organize,
         "Benchmark": benchmark, "Settings": settings}

if page == "Settings":
    # Settings never needs the stores — configurable even if the DB is down.
    settings.render(components)
elif boot_error is not None:
    st.error("Could not initialise the OmniFile stores.")
    st.caption("PostgreSQL must be running and METADATA_DATABASE_URL set (repo-root .env).")
    st.code("".join(traceback.format_exception(type(boot_error), boot_error,
                                               boot_error.__traceback__)))
else:
    VIEWS[page].render(components)

# ── Logs ──────────────────────────────────────────────────────────────────
with st.expander("🧾 Execution logs"):
    lines = logs()
    st.code("\n".join(lines[-200:]) if lines else "No log output yet.", language="text")
    if st.button("Clear logs"):
        clear()
        st.rerun()

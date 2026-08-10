"""Settings view — LLM provider/model/params + a connection test."""
from __future__ import annotations

import streamlit as st

from e2e.lib import components as C


def render(_components: dict) -> None:
    st.markdown("## ⚙️ Settings")

    st.markdown("### LLM provider")
    provider = st.radio(
        "Provider", ["groq", "ollama"],
        index=0 if st.session_state.get("llm_provider", "groq") == "groq" else 1,
        format_func=lambda p: {"groq": "Groq (cloud)", "ollama": "Ollama (local)"}[p],
        horizontal=True,
    )
    st.session_state.llm_provider = provider

    if provider == "groq":
        options = C.GROQ_MODELS
        current = st.session_state.get("groq_model", options[0])
        choice = st.selectbox("Groq model", options + ["custom…"],
                              index=options.index(current) if current in options else len(options))
        if choice == "custom…":
            st.session_state.groq_model = st.text_input("Custom Groq model id", value=current)
        else:
            st.session_state.groq_model = choice
        status = C.llm_status()
        (st.success if status["key_ok"] else st.error)(
            f"GROQ_API_KEYS {'loaded ✓' if status['key_ok'] else 'MISSING ✗ — add it to .env'}"
        )
    else:
        st.session_state.ollama_base_url = st.text_input(
            "Ollama base URL", value=st.session_state.get("ollama_base_url"))
        st.session_state.ollama_model = st.text_input(
            "Ollama model", value=st.session_state.get("ollama_model"))
        st.caption("Requires a running Ollama server with the model pulled.")

    st.markdown("### Generation parameters")
    c1, c2 = st.columns(2)
    st.session_state.temperature = c1.slider("Temperature", 0.0, 1.0,
                                             float(st.session_state.get("temperature", 0.2)), 0.05)
    st.session_state.max_tokens = c2.number_input("Max answer tokens", 128, 8192,
                                                  int(st.session_state.get("max_tokens", 1024)), 128)
    with st.expander("Advanced"):
        st.session_state.max_context_tokens = st.number_input(
            "Context budget (tokens packed from retrieved chunks)",
            1000, 32000, int(st.session_state.get("max_context_tokens", 6000)), 500)

    st.markdown("### Retrieval defaults (Search & Ask)")
    c3, c4 = st.columns(2)
    st.session_state.default_top_k = c3.slider(
        "Default top_k", 1, 25, int(st.session_state.get("default_top_k", 5)))
    st.session_state.default_strategy = c4.selectbox(
        "Default strategy", ["hybrid", "dense", "sparse"],
        index=["hybrid", "dense", "sparse"].index(st.session_state.get("default_strategy", "hybrid")))

    st.divider()
    if st.button("🔌 Test LLM connection", type="primary"):
        # Settings changed → force the answer service to rebuild with them.
        st.session_state.answer_service = None
        with st.spinner("Pinging the model…"):
            ok, message = C.test_llm_connection()
        (st.success if ok else st.error)(message)

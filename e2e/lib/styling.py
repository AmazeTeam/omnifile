"""CSS + small HTML render helpers shared across views."""
from __future__ import annotations

CSS = """
<style>
  :root { --of-blue:#1f6feb; --of-blue-dark:#0d419d; --of-blue-soft:#e8f0fe; }
  .block-container { padding-top:1.6rem; max-width:1300px; }
  .of-hero {
      background:linear-gradient(135deg,#1f6feb 0%,#0d419d 100%);
      padding:1.3rem 1.6rem; border-radius:16px; margin-bottom:1.1rem;
      box-shadow:0 6px 22px rgba(31,111,235,.25);
  }
  .of-hero h1 { color:#fff; margin:0; font-size:1.7rem; font-weight:700; letter-spacing:-.5px; }
  .of-hero p  { color:#cfe0ff; margin:.3rem 0 0; font-size:.98rem; }
  .of-card {
      background:var(--of-card-bg,#fff); border:1px solid rgba(31,111,235,.16);
      border-radius:14px; padding:1.0rem 1.2rem; margin-bottom:.8rem;
  }
  .of-metric {
      background:var(--of-card-bg,#fff); border:1px solid rgba(31,111,235,.18);
      border-left:5px solid var(--of-blue); border-radius:12px;
      padding:.8rem 1rem; height:100%;
  }
  .of-metric .lbl { font-size:.72rem; text-transform:uppercase; letter-spacing:.6px;
                    color:#6b7a90; font-weight:600; }
  .of-metric .val { font-size:1.5rem; font-weight:700; color:var(--of-blue); line-height:1.25; }
  .of-status { font-size:.82rem; color:#6b7a90; padding:.2rem 0 .6rem; }
  .of-status b { color:var(--of-blue); }
  .of-stage { padding:.4rem .2rem; font-size:.94rem; }
  .of-pill {
      display:inline-block; padding:.15rem .6rem; border-radius:999px;
      font-size:.72rem; font-weight:700; margin-right:.35rem;
  }
  .of-pill.dense  { background:#e8f0fe; color:#0d419d; }
  .of-pill.sparse { background:#e6f7ed; color:#0f6a3d; }
  .of-pill.hybrid { background:#f3e8ff; color:#5b21b6; }
  .of-pill.image  { background:#fff2d9; color:#8a5a00; }
  .of-pill.text   { background:#eef1f5; color:#43506b; }
  .of-path { font-family:ui-monospace,Consolas,monospace; font-size:.79rem; color:#6b7a90;
             word-break:break-all; }
  .of-cite { border-left:3px solid var(--of-blue); padding:.3rem .7rem; margin:.3rem 0;
             background:var(--of-blue-soft); border-radius:0 8px 8px 0; font-size:.9rem; }
  .stButton > button { border-radius:10px; font-weight:600; }
  @media (prefers-color-scheme: dark) {
      :root { --of-card-bg:#161b22; --of-blue-soft:#12233d; }
      .of-card, .of-metric { border-color:rgba(88,166,255,.22); }
  }
</style>
"""


def metric_card(label: str, value) -> str:
    return f'<div class="of-metric"><div class="lbl">{label}</div><div class="val">{value}</div></div>'


def mode_pill(sources: list[str]) -> str:
    if len(sources) > 1:
        return '<span class="of-pill hybrid">HYBRID</span>'
    if sources and sources[0] == "sparse":
        return '<span class="of-pill sparse">SPARSE</span>'
    return '<span class="of-pill dense">DENSE</span>'


def kind_badge(source_kind: str) -> str:
    """A pill marking whether a chunk/result/citation is document text or came
    from an image (via the VLM)."""
    if source_kind == "image":
        return '<span class="of-pill image">🖼 IMAGE</span>'
    return '<span class="of-pill text">TEXT</span>'


# Display stages for the folder-index progress panel.
STAGES = [
    ("Discovery", "Walking the folder and enqueuing jobs"),
    ("Extraction", "Reading file content + pulling out embedded images"),
    ("Chunking", "Splitting text (runs inside Extraction)"),
    ("Image Analysis", "Describing & transcribing images with the VLM"),
    ("Embedding", "Generating vectors"),
    ("Storage", "Writing to PostgreSQL"),
]
ICONS = {"done": "✅", "running": "⏳", "pending": "⚪", "failed": "❌"}


def stage_state(status: dict) -> dict[str, str]:
    """Map the engine's job-status snapshot onto the display stages."""
    counts = status.get("counts", {})
    active = status.get("active", False)
    done_flag = status.get("discovery_done", False)

    def any_of(*names: str) -> int:
        return sum(counts.get(n, 0) for n in names)

    finished = counts.get("done", 0)
    state = {"Discovery": "done" if done_flag else "running"}
    extracting = any_of("queued_extract", "extracting")
    analyzing = any_of("queued_analyze_image", "analyzing_image", "analyzing_images")
    embedding = any_of("queued_embed", "embedding")
    storing = any_of("queued_store", "storing")
    for name, pending in (("Extraction", extracting), ("Chunking", extracting),
                          ("Image Analysis", analyzing),
                          ("Embedding", embedding), ("Storage", storing)):
        if pending:
            state[name] = "running"
        elif finished:
            state[name] = "done"
        else:
            state[name] = "pending"
    return state

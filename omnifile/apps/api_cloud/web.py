"""GET / -- a minimal, self-contained backend debugging page. NOT the
product frontend and not a login destination (the OAuth callback redirects
to apps/ui, config.frontend_url -- see auth.py) as of Milestone 4/5, which
made apps/ui the one real frontend for both desktop and cloud.

Kept, deliberately, as a zero-dependency way to exercise every cloud route
(auth, Drive, index, search, ask) directly against this server, without
apps/ui running -- useful for isolating whether a bug is backend-only.
Single static HTML file with inline vanilla JS, no build step. Do not grow
this into a second frontend; new user-facing features belong in apps/ui.
"""
from __future__ import annotations

from fastapi import APIRouter
from starlette.responses import HTMLResponse

router = APIRouter()

_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>OmniFile Cloud</title>
<style>
  body { font-family: system-ui, sans-serif; max-width: 720px; margin: 40px auto; padding: 0 16px; }
  button { cursor: pointer; }
  #results li { margin-bottom: 8px; }
  #answer { white-space: pre-wrap; border: 1px solid #ccc; padding: 8px; min-height: 2em; }
  .muted { color: #666; font-size: 0.9em; }
  section { margin-bottom: 28px; }
</style>
</head>
<body>
<h1>OmniFile Cloud (MVP)</h1>

<section id="auth-section">
  <p id="auth-status">Checking sign-in status...</p>
  <a id="login-link" href="/auth/google/login" style="display:none">Sign in with Google</a>
  <button id="logout-btn" style="display:none">Sign out</button>
</section>

<section id="drive-section" style="display:none">
  <h2>1. Connect a Drive folder</h2>
  <p id="drive-status" class="muted"></p>
  <input id="folder-link-input" type="text" placeholder="Paste a Google Drive folder link or ID" size="50">
  <button id="connect-folder-btn">Connect folder</button>
  <p id="folder-error" style="color: #b00; display:none"></p>
</section>

<section id="index-section" style="display:none">
  <h2>2. Index</h2>
  <button id="index-btn">Index selected folder</button>
  <p id="index-status" class="muted"></p>
</section>

<section id="search-section" style="display:none">
  <h2>3. Search</h2>
  <input id="search-input" type="text" placeholder="Search your documents" size="40">
  <button id="search-btn">Search</button>
  <ul id="results"></ul>
</section>

<section id="ask-section" style="display:none">
  <h2>4. Ask</h2>
  <input id="ask-input" type="text" placeholder="Ask a question" size="40">
  <button id="ask-btn">Ask</button>
  <div id="answer"></div>
</section>

<script>
async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok && response.status !== 202) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || (response.status + " " + response.statusText));
  }
  return response;
}

function show(id) { document.getElementById(id).style.display = ""; }
function hide(id) { document.getElementById(id).style.display = "none"; }

async function checkAuth() {
  try {
    const response = await api("/me");
    const user = await response.json();
    document.getElementById("auth-status").textContent = "Signed in as " + user.email;
    hide("login-link");
    document.getElementById("logout-btn").style.display = "";
    show("drive-section");
    show("index-section");
    show("search-section");
    show("ask-section");
    await checkDriveStatus();
  } catch (e) {
    document.getElementById("auth-status").textContent = "Not signed in.";
    document.getElementById("login-link").style.display = "";
    hide("drive-section"); hide("index-section"); hide("search-section"); hide("ask-section");
  }
}

async function checkDriveStatus() {
  const response = await api("/drive/status");
  const status = await response.json();
  document.getElementById("drive-status").textContent = status.connected && status.folderName
    ? "Selected folder: " + status.folderName
    : "No folder selected yet.";
}

document.getElementById("logout-btn").addEventListener("click", async () => {
  await api("/auth/logout", { method: "POST" });
  await checkAuth();
});

document.getElementById("connect-folder-btn").addEventListener("click", async () => {
  const link = document.getElementById("folder-link-input").value;
  const errorEl = document.getElementById("folder-error");
  errorEl.style.display = "none";
  try {
    await api("/drive/folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ folderLink: link }),
    });
    await checkDriveStatus();
  } catch (e) {
    errorEl.textContent = e.message;
    errorEl.style.display = "";
  }
});

document.getElementById("index-btn").addEventListener("click", async () => {
  const statusEl = document.getElementById("index-status");
  try {
    await api("/index", { method: "POST" });
    statusEl.textContent = "Indexing started...";
    const poll = setInterval(async () => {
      const response = await api("/index/status");
      const status = await response.json();
      statusEl.textContent = "counts: " + JSON.stringify(status.counts) + (status.active ? " (running)" : " (done)");
      if (status.discoveryDone && !status.active) clearInterval(poll);
    }, 1500);
  } catch (e) {
    statusEl.textContent = "Error: " + e.message;
  }
});

document.getElementById("search-btn").addEventListener("click", async () => {
  const query = document.getElementById("search-input").value;
  const list = document.getElementById("results");
  list.innerHTML = "Searching...";
  try {
    const response = await api("/search?q=" + encodeURIComponent(query));
    const results = await response.json();
    list.innerHTML = "";
    results.forEach((r) => {
      const li = document.createElement("li");
      li.textContent = r.path + " -- " + r.text.slice(0, 200);
      list.appendChild(li);
    });
  } catch (e) {
    list.innerHTML = "Error: " + e.message;
  }
});

document.getElementById("ask-btn").addEventListener("click", async () => {
  const question = document.getElementById("ask-input").value;
  const answerEl = document.getElementById("answer");
  answerEl.textContent = "";
  const response = await fetch("/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: question, topK: 5 }),
  });
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\\n\\n");
    buffer = frames.pop();
    for (const frame of frames) {
      const lines = frame.split("\\n");
      const eventLine = lines.find((l) => l.startsWith("event: "));
      const dataLine = lines.find((l) => l.startsWith("data: "));
      if (!eventLine || !dataLine) continue;
      const event = eventLine.slice(7);
      const data = JSON.parse(dataLine.slice(6));
      if (event === "delta") answerEl.textContent += data.text;
      if (event === "error") answerEl.textContent += "\\n[error: " + data.message + "]";
      if (event === "done" && data.citations && data.citations.length) {
        answerEl.textContent += "\\n\\nSources: " + data.citations.map((c) => c.path).join(", ");
      }
    }
  }
});

checkAuth();
</script>
</body>
</html>
"""


@router.get("/", response_class=HTMLResponse)
def index_page() -> str:
    return _PAGE

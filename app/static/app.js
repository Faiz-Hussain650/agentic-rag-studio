// no framework / build step, just plain JS

const EXAMPLES = [
  "How many PTO days does a new employee get in their first year, and can unused days roll over?",
  "Which product generated the most revenue in Q2 2026, and what is its rated battery life?",
  "How many battery-related support tickets were filed for the firmware version blamed in the March 2026 postmortem?",
  "How does the Hermes-C1's payload compare with the Universal Robots UR10e?",
];

const SERVER_LABELS = { local_data: "Local data", web_search: "Search", cloud_engine: "Cloud" };

const state = {
  mode: "agentic",
  model: null,
  sessionId: localStorage.getItem("sessionId") || newId(),
  userId: localStorage.getItem("userId") || "demo-user",
  busy: false,
};
localStorage.setItem("sessionId", state.sessionId);
localStorage.setItem("userId", state.userId);

const $ = (selector) => document.querySelector(selector);

function newId() {
  return crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2);
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// fallback if the marked/DOMPurify CDN doesn't load (e.g. offline)
function basicMarkdown(text) {
  const inline = (s) =>
    s.replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|\W)\*([^*\n]+)\*(?=\W|$)/g, "$1<em>$2</em>");

  let html = "";
  let list = null;
  let inCode = false;
  let paragraph = [];

  const flushParagraph = () => {
    if (paragraph.length) html += `<p>${inline(paragraph.join("<br>"))}</p>`;
    paragraph = [];
  };
  const closeList = () => {
    if (list) html += `</${list}>`;
    list = null;
  };

  for (const line of escapeHtml(text).split("\n")) {
    if (line.trim().startsWith("```")) {
      flushParagraph();
      closeList();
      html += inCode ? "</code></pre>" : "<pre><code>";
      inCode = !inCode;
      continue;
    }
    if (inCode) {
      html += line + "\n";
      continue;
    }

    const heading = line.match(/^(#{1,4})\s+(.*)/);
    const bullet = line.match(/^\s*[-*]\s+(.*)/);
    const numbered = line.match(/^\s*\d+[.)]\s+(.*)/);

    if (heading) {
      flushParagraph();
      closeList();
      const level = Math.min(heading[1].length + 2, 6);
      html += `<h${level}>${inline(heading[2])}</h${level}>`;
    } else if (bullet || numbered) {
      flushParagraph();
      const kind = bullet ? "ul" : "ol";
      if (list !== kind) {
        closeList();
        html += `<${kind}>`;
        list = kind;
      }
      html += `<li>${inline((bullet || numbered)[1])}</li>`;
    } else if (!line.trim()) {
      flushParagraph();
      closeList();
    } else {
      closeList();
      paragraph.push(line);
    }
  }
  flushParagraph();
  closeList();
  if (inCode) html += "</code></pre>";
  return html;
}

function renderMarkdown(text) {
  const html = window.marked && window.DOMPurify ? DOMPurify.sanitize(marked.parse(text)) : basicMarkdown(text);
  // [1] / [2, 3] -> little citation badges
  return html.replace(/\[(\d+(?:\s*,\s*\d+)*)\]/g, (_, nums) =>
    nums.split(/\s*,\s*/).map((n) => `<span class="cite" data-source="${n}">${n}</span>`).join("")
  );
}

// --- streaming ---

async function streamChat(endpoint, body, onEvent) {
  const response = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch (_) {}
    onEvent({ type: "error", message: detail });
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary;
    while ((boundary = buffer.indexOf("\n\n")) !== -1) {
      const raw = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const line = raw.split("\n").find((l) => l.startsWith("data: "));
      if (line) {
        try { onEvent(JSON.parse(line.slice(6))); } catch (err) { console.warn("Bad event", raw, err); }
      }
    }
  }
}

// --- rendering ---

function createAnswerPane(mode) {
  const pane = el("div", "answer");
  const label = el("div", `answer-label ${mode}`, mode === "rag" ? "● Classic RAG" : "● Agentic RAG");
  const status = el("div", "status-line", "Starting…");
  const body = el("div", "answer-body typing");
  const metrics = el("div", "metrics");
  const sources = el("details", "sources");
  sources.hidden = true;
  pane.append(label, status, body, sources, metrics);
  return { pane, status, body, metrics, sources, text: "", sourceList: [], frame: null };
}

function scheduleRender(view) {
  if (view.frame) return;
  view.frame = requestAnimationFrame(() => {
    view.frame = null;
    view.body.innerHTML = renderMarkdown(view.text);
    attachCitationTooltips(view);
    scrollToBottom();
  });
}

function attachCitationTooltips(view) {
  view.body.querySelectorAll(".cite").forEach((badge) => {
    const source = view.sourceList.find((s) => String(s.id) === badge.dataset.source);
    if (source) badge.title = `${source.citation}\n\n${(source.content || "").slice(0, 300)}`;
  });
}

function renderSources(view, sources) {
  view.sourceList = sources;
  view.sources.innerHTML = "";
  if (!sources.length) return;
  view.sources.hidden = false;
  view.sources.append(el("summary", null, `${sources.length} source${sources.length === 1 ? "" : "s"}`));
  for (const source of sources) {
    const item = el("div", "source");
    const title = el("div", "source-title");
    title.append(el("span", "badge", source.source_type || "doc"));
    const name = String(source.source || "").startsWith("http") ? el("a") : el("span");
    name.textContent = `[${source.id}] ${source.citation || source.source}`;
    if (name.tagName === "A") { name.href = source.source; name.target = "_blank"; name.rel = "noopener"; }
    title.append(name);
    item.append(title, el("div", "source-snippet", source.content || ""));
    view.sources.append(item);
  }
}

function renderMetrics(view, data) {
  const usage = data.usage || {};
  const items = [
    `${(data.latency_ms / 1000).toFixed(1)}s`,
    `${usage.total_tokens ?? "?"} tokens`,
    `${usage.llm_calls ?? "?"} LLM calls`,
    `${data.tool_calls} tool calls`,
  ];
  if (data.agents_used && data.agents_used.length) items.push(`agents: ${data.agents_used.join(", ")}`);
  view.metrics.innerHTML = "";
  items.forEach((text) => view.metrics.append(el("span", "metric", text)));
}

function createTraceRun(mode, query) {
  const run = el("div", "run");
  const title = el("div", "run-title");
  title.append(el("span", `answer-label ${mode}`, mode === "rag" ? "Classic RAG" : "Agentic RAG"));
  title.append(el("span", "q", query));
  run.append(title);
  $("#trace").prepend(run);
  return run;
}

function addTraceStep(run, kind, agent, content, prose = false) {
  const step = el("div", `step ${kind}`);
  const head = el("div", "step-head");
  head.append(el("span", "step-kind", kind));
  if (agent) head.append(el("span", "step-agent", agent));
  step.append(head);
  if (content instanceof Node) {
    step.append(content);
  } else if (content) {
    step.append(el("div", `step-body${prose ? " prose" : ""}`, content));
  }
  run.append(step);
}

function handleEvent(view, run, event) {
  switch (event.type) {
    case "status":
      view.status.textContent = event.message + "…";
      if (event.task) addTraceStep(run, "delegated", event.agent, event.task, true);
      break;
    case "memory": {
      const facts = event.long_term_facts || [];
      const summary = `${event.short_term_messages} recent messages` +
        (facts.length ? `\nLong-term facts:\n• ${facts.join("\n• ")}` : "\nNo long-term facts recalled");
      addTraceStep(run, "memory", "aggregator", summary, true);
      break;
    }
    case "plan": {
      const box = el("div");
      if (event.reasoning) box.append(el("div", "step-body prose", event.reasoning));
      const list = el("ol", "plan-steps");
      (event.steps || []).forEach((s) => list.append(el("li", null, `${s.agent}: ${s.task}`)));
      if (!event.needs_retrieval) list.append(el("li", null, "No retrieval needed"));
      box.append(list);
      addTraceStep(run, "plan", "aggregator", box);
      break;
    }
    case "action":
      addTraceStep(run, "action", event.agent, `${event.tool}(${JSON.stringify(event.args)})`);
      break;
    case "observation":
      addTraceStep(run, event.error ? "error" : "observation", event.agent,
        (event.seconds ? `[${event.seconds}s] ` : "") + (event.preview || ""));
      break;
    case "thought":
      addTraceStep(run, "thought", event.agent, event.text, true);
      break;
    case "sources":
      renderSources(view, event.sources || []);
      break;
    case "token":
      view.status.textContent = "";
      view.text += event.text;
      scheduleRender(view);
      break;
    case "done":
      view.status.textContent = "";
      view.body.classList.remove("typing");
      scheduleRender(view);
      renderMetrics(view, event);
      addTraceStep(run, "done", null, `${(event.latency_ms / 1000).toFixed(1)}s · ${event.usage?.total_tokens ?? "?"} tokens`);
      break;
    case "error":
      view.status.textContent = "";
      view.body.classList.remove("typing");
      view.text += `\n\n**Error:** ${event.message}`;
      scheduleRender(view);
      addTraceStep(run, "error", event.agent, event.message);
      break;
  }
}

function scrollToBottom() {
  const box = $("#messages");
  box.scrollTop = box.scrollHeight;
}

// --- actions ---

async function ask(query) {
  if (state.busy || !query.trim()) return;
  state.busy = true;
  $("#send-btn").disabled = true;
  $("#empty-state")?.remove();

  $("#messages").append(el("div", "user-msg", query));
  const modes = state.mode === "compare" ? ["rag", "agentic"] : [state.mode];
  const row = el("div", `answer-row${modes.length > 1 ? " compare" : ""}`);
  $("#messages").append(row);
  scrollToBottom();

  const body = { query, model: state.model, session_id: state.sessionId, user_id: state.userId };
  const runs = modes.map((mode) => {
    const view = createAnswerPane(mode);
    row.append(view.pane);
    const trace = createTraceRun(mode, query);
    const endpoint = mode === "rag" ? "/api/rag/chat" : "/api/agent/chat";
    return streamChat(endpoint, body, (event) => handleEvent(view, trace, event)).catch((err) =>
      handleEvent(view, trace, { type: "error", message: err.message })
    );
  });

  await Promise.all(runs);
  state.busy = false;
  $("#send-btn").disabled = false;
  $("#query").focus();
}

async function loadModels() {
  const data = await (await fetch("/api/models")).json();
  const select = $("#model-select");
  select.innerHTML = "";
  for (const model of data.models) {
    const option = el("option", null, model.id + (model.configured ? "" : "  (no key)"));
    option.value = model.id;
    option.disabled = !model.configured;
    select.append(option);
  }
  const preferred = localStorage.getItem("model");
  const usable = data.models.filter((m) => m.configured).map((m) => m.id);
  state.model = usable.includes(preferred) ? preferred : (usable.includes(data.default) ? data.default : usable[0]);
  if (state.model) select.value = state.model;
}

async function loadHealth() {
  try {
    const data = await (await fetch("/api/health")).json();
    const box = $("#servers");
    box.innerHTML = "";
    for (const [name, info] of Object.entries(data.mcp_servers)) {
      const pill = el("span", "server-pill");
      pill.title = info.connected ? `Tools: ${info.tools.join(", ")}` : `Offline: ${info.error}`;
      pill.append(el("span", `dot${info.connected ? " ok" : ""}`), document.createTextNode(SERVER_LABELS[name] || name));
      box.append(pill);
    }
  } catch (err) {
    console.warn("Health check failed", err);
  }
}

async function openMemory() {
  const data = await (await fetch(`/api/memory/${encodeURIComponent(state.userId)}`)).json();
  $("#memory-user").textContent = state.userId;
  const list = $("#memory-list");
  list.innerHTML = "";
  if (!data.facts.length) list.append(el("li", "muted", "Nothing yet - tell the agent about yourself or your work."));
  data.facts.forEach((fact) => list.append(el("li", null, fact)));
  $("#memory-dialog").showModal();
}

function setupUI() {
  const examples = $("#examples");
  EXAMPLES.forEach((text) => {
    const button = el("button", "example", text);
    button.type = "button";
    button.addEventListener("click", () => ask(text));
    examples.append(button);
  });

  document.querySelectorAll("#mode-switch button").forEach((button) => {
    button.addEventListener("click", () => {
      document.querySelectorAll("#mode-switch button").forEach((b) => b.classList.remove("active"));
      button.classList.add("active");
      state.mode = button.dataset.mode;
    });
  });

  $("#model-select").addEventListener("change", (e) => {
    state.model = e.target.value;
    localStorage.setItem("model", state.model);
  });

  const textarea = $("#query");
  textarea.addEventListener("input", () => {
    textarea.style.height = "auto";
    textarea.style.height = Math.min(textarea.scrollHeight, 160) + "px";
  });
  textarea.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("#composer").requestSubmit();
    }
  });
  $("#composer").addEventListener("submit", (e) => {
    e.preventDefault();
    const query = textarea.value;
    textarea.value = "";
    textarea.style.height = "auto";
    ask(query);
  });

  $("#new-chat-btn").addEventListener("click", async () => {
    await fetch(`/api/sessions/${encodeURIComponent(state.sessionId)}`, { method: "DELETE" });
    state.sessionId = newId();
    localStorage.setItem("sessionId", state.sessionId);
    location.reload();
  });
  $("#clear-trace").addEventListener("click", () => ($("#trace").innerHTML = ""));
  $("#memory-btn").addEventListener("click", openMemory);
  $("#close-memory").addEventListener("click", () => $("#memory-dialog").close());
  $("#forget-btn").addEventListener("click", async () => {
    await fetch(`/api/memory/${encodeURIComponent(state.userId)}`, { method: "DELETE" });
    openMemory();
  });
}

setupUI();
loadModels();
loadHealth();
setInterval(loadHealth, 15000);

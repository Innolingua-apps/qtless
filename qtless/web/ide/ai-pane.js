// The AI pane: the chat (chat.js) mounted in the IDE's right-hand pane. chat.js reads
// `window.qtlessEditor`; here that is the
// notebook: each message carries a snapshot of it (the server sends the model its outline,
// with the selected cell in full), circuits in replies become circuit
// cells, and run and sweep cards insert their cells ("Insert as cell"). The model proposes notebook
// changes with notebook_propose (proposals.js); the person applies or rejects them.
import { api, circuitQasm } from "../shared/api.js";
import { blankCell } from "./notebook.js";
import { createProposals } from "./proposals.js";
import { fillIcons } from "./icons.js";

const MARKUP = `
<section class="chat-panel ai-chat" id="chat-panel" aria-label="Chat">
  <div class="chat-head">
    <button type="button" id="sidebar-toggle" class="chat-switch" aria-controls="sidebar" aria-expanded="false" title="Saved chats">
      <span id="chat-title" class="chat-title">New chat</span><span class="step-caret" aria-hidden="true"></span>
    </button>
    <label class="small auto-apply" title="Apply this chat's notebook proposals without asking (not deletions)">
      <input type="checkbox" id="auto-apply"> Auto-apply
    </label>
  </div>
  <nav class="chat-pop" id="sidebar" aria-label="Chats">
    <div class="chat-pop-row">
      <input id="chat-search" type="search" placeholder="Search chats" aria-label="Search chats" autocomplete="off">
      <button type="button" id="new-chat" class="new-chat small" aria-label="New chat" title="New chat"><svg data-icon="plus"></svg></button>
    </div>
    <div id="chat-list" class="chat-list"></div>
  </nav>
  <details class="chat-project" id="side">
    <summary class="small">Project</summary>
    <div id="chat-summary" class="muted small">Start a conversation to see its project.</div>
  </details>
  <div class="log-wrap">
    <div id="log" class="log" aria-live="polite">
      <div id="empty" class="empty">
        <h2>What shall we explore?</h2>
        <p class="muted small">Claude sees this notebook with each message and proposes changes for you to apply.</p>
        <div class="starters">
          <button type="button" data-prompt="Explain what the selected circuit does.">Explain this circuit</button>
          <button type="button" data-prompt="Run the selected circuit and summarise the result.">Run it</button>
          <button type="button" data-prompt="Sweep the selected circuit's first parameter and tell me where the minimum is.">Sweep a parameter</button>
        </div>
        <label class="project-pick small muted">Project
          <input id="project" list="projects" placeholder="new, named after the chat" autocomplete="off">
        </label>
        <datalist id="projects"></datalist>
      </div>
      <div id="thread" class="thread"></div>
    </div>
    <button type="button" id="latest" class="latest" hidden>Latest <svg data-icon="arrow-down"></svg></button>
  </div>
  <form id="composer" class="composer">
    <div class="composer-box">
      <div id="attachments" class="attach-chips" hidden></div>
      <textarea id="message" rows="1" placeholder="Ask about this notebook or describe an experiment" aria-label="Message"></textarea>
      <div class="composer-row">
        <button type="button" id="attach" class="attach" aria-label="Attach files" title="Attach .qasm, .json or .txt files">
          <svg data-icon="paperclip"></svg>
        </button>
        <input type="file" id="attach-input" accept=".qasm,.json,.txt" multiple hidden>
        <select id="model" aria-label="Model"></select>
        <span id="turn-status" class="muted small"></span>
        <button type="submit" id="send" class="send" aria-label="Send" title="Send (Enter)">
          <svg data-icon="arrow-up" class="i-send"></svg>
          <svg data-icon="square" class="i-stop"></svg>
        </button>
      </div>
    </div>
  </form>
</section>`;

// The circuit a message carries: the selected cell's if it is a circuit, else the circuit the
// selected run or sweep cell uses, else none.
function selectedQasm(nb) {
  const c = nb?.cells[nb.sel];
  if (!c) return "";
  const m = c.data.metadata?.qtless || {};
  if (m.kind === "circuit") return c.view.source();
  const used = m.circuit && nb.cells.find(x => x.data.id === m.circuit);
  return used ? used.view.source() : "";
}

// The open notebook as the server's outline builder takes it (qtless/outline.py): the cells' sources
// and qtless metadata (outputs included), stale marks and circuit errors, and the selection.
function snapshot(ide, nb) {
  const tabs = ide.shell?.tabs;
  return {
    path: ide.files?.doc()?.path || (tabs ? tabs.title(tabs.active()) : null) || null,
    sel: nb.sel,
    auto_apply: !!document.getElementById("auto-apply")?.checked,  // the model says what happens to its proposals
    cells: nb.cells.map(c => ({ id: c.data.id, type: c.data.cell_type, source: c.view.source(),
      qtless: c.data.metadata?.qtless || null, stale: !!c.stale, error: c.view.error?.() || null })),
  };
}

// A run or sweep tool call as notebook cells: a stored run comes back with its output; otherwise a
// circuit cell and a run or sweep cell, ready to run.
async function insertCall(nb, name, input, result) {
  if (name === "run" && result?.run_id) {
    try { return nb.insertStoredRun(await api("/api/runs/get", { id: result.run_id })); } catch { /* not stored: cells */ }
  }
  const qasm = await circuitQasm(input.circuit);
  const observable = typeof input.observable === "string" ? input.observable : "";
  const params = { ...(input.params || {}) };
  if (name === "run") {
    const accuracy = input.max_bond || input.min_coeff ? { max_bond: input.max_bond || null, min_coeff: input.min_coeff || null } : null;
    return nb.insertPair(qasm, params, { kind: "run", observable, shots: input.shots || null, noise: input.depolarizing || null,
      method: input.method || "auto", accuracy });
  }
  const [axis, ...rest] = input.axes || [];
  for (const a of rest) params[a.param] ??= a.start;  // a sweep cell sweeps one parameter
  return nb.insertPair(qasm, params, { kind: "sweep", observable, param: axis?.param ?? null, start: axis?.start ?? 0,
    stop: axis?.stop ?? Math.PI, points: axis?.points ?? 21 });
}

export async function mountAI({ ide, host }) {
  host.innerHTML = MARKUP;
  fillIcons(host);
  const nb = () => ide.notebook;
  const chatId = () => (/#chat=([0-9a-f]+)/.exec(location.hash) || [])[1] || null;
  const proposals = createProposals({ nb, chatId });
  window.qtlessEditor = {
    loadLabel: "Insert circuit cell",
    circuitWord: "the selected circuit",
    emptyWord: "no circuit selected",
    qasm: () => selectedQasm(nb()),
    notebook: () => (nb() ? snapshot(ide, nb()) : null),
    async load(qasm) {
      if (!nb()) throw new Error("no notebook open");
      nb().insert(null, "below", blankCell("circuit", qasm));
    },
    canInsert: name => name === "run" || name === "sweep",
    proposal: (p, opts) => proposals.proposal(p, opts),
    reports: () => proposals.reports(),
    reported: list => proposals.reported(list),
    reset: () => { proposals.reset(); toggle.checked = false; },  // a chat starts with it off; started() restores a saved one
    started: () => { proposals.started(); syncAuto(); },
    async insert(name, input, result) {
      if (!nb()) throw new Error("no notebook open");
      await insertCall(nb(), name, input, result);
    },
  };
  const toggle = host.querySelector("#auto-apply");
  const syncAuto = () => { toggle.checked = proposals.auto.get(); };
  toggle.addEventListener("change", () => proposals.auto.set(toggle.checked));
  window.addEventListener("hashchange", syncAuto);
  await import("../chat.js");
  syncAuto();
  return {
    focus: () => document.getElementById("message")?.focus(),
    newChat: () => document.getElementById("new-chat")?.click(),
    // a message to finish: replaces what is in the composer, cursor at the end
    prefill(text) {
      const m = document.getElementById("message");
      if (!m) return;
      m.value = text;
      m.dispatchEvent(new Event("input", { bubbles: true }));
      m.focus();
      m.setSelectionRange(text.length, text.length);
    },
  };
}

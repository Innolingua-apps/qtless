// Qtless chat: a conversation over the qtless tools, streamed from /api/chat/send. It is mounted
// in the IDE's AI pane (ide/ai-pane.js), which sets window.qtlessEditor to the notebook: each
// message then carries the notebook, circuits in tool calls or ```qasm blocks (and run and sweep
// cards) get "Insert as cell", and notebook proposals are drawn by editor.proposal, which also
// reports what became of them on the next send. The model never writes into the notebook itself.
import { api, circuitQasm } from "./shared/api.js";
import { ALIASES, modelLabel } from "./shared/models.js";
import { $, elc as el, fmtNum as fmt, esc, copyText } from "./shared/dom.js";
import { markdown } from "./shared/markdown.js";
import { summariseArgs, exactnessWords, cardTitle, parseResult, facts, evaluateFacts, evaluationIds, leaderboardTable } from "./shared/cards.js";
import { renderView } from "./shared/plot.js";
import { icon } from "./ide/icons.js";

const editor = window.qtlessEditor || null;
const state = { id: null, project: null, busy: false, cards: new Map(), pending: null, editorSent: null, files: [] };

// The log follows new output only while it is scrolled to the bottom; otherwise a
// "Latest" button offers the way back.
let follow = true;

function atBottom() {
  const log = $("log");
  return log.scrollHeight - log.scrollTop - log.clientHeight < 40;
}

function scrollDown(force) {
  if (force) follow = true;
  if (follow) $("log").scrollTop = $("log").scrollHeight;
  $("latest").hidden = follow;
}

$("log").addEventListener("scroll", () => {
  follow = atBottom();
  $("latest").hidden = follow;
});
$("latest").addEventListener("click", () => {
  $("log").scrollTo({ top: $("log").scrollHeight, behavior: "smooth" });
  follow = true;
  $("latest").hidden = true;
});

// Entries go into the centred thread; the model's first entry after a message gets its avatar.
let avatarDue = false;
let replaying = false;  // redrawing a saved chat: no live timings

function put(node) {
  if (!node.classList.contains("thinking")) thought = null;
  if (!node.classList.contains("card")) endStep();
  if (avatarDue && !node.classList.contains("user")) {
    avatarDue = false;
    const who = el("div", "who");
    who.append(el("span", "avatar"), el("span", "", "Qtless"));
    $("thread").append(who);
  }
  if (node.classList.contains("card")) return stepFor().body.append(node);
  $("thread").append(node);
}

// -- tool steps: consecutive tool calls fold into one line; open while one runs --------
let step = null;

function stepFor() {
  if (step) return step;
  const box = el("div", "steps open");
  const head = el("button", "steps-head");
  head.type = "button";
  head.setAttribute("aria-expanded", "true");
  const icon = el("span", "step-icon");
  const label = el("span", "step-label");
  const time = el("span", "step-time muted");
  head.append(icon, label, time, el("span", "step-caret"));
  const body = el("div", "steps-body");
  box.append(head, body);
  step = { box, head, label, time, body, calls: [], t0: performance.now(), user: false };
  const s = step;
  head.addEventListener("click", () => {
    s.user = true;
    setOpen(s, !s.box.classList.contains("open"));
  });
  $("thread").append(box);
  return step;
}

function setOpen(s, open) {
  s.box.classList.toggle("open", open);
  s.head.setAttribute("aria-expanded", String(open));
}

function drawStep(s) {
  const running = s.calls.filter((c) => c.state === "running").length;
  const failed = s.calls.filter((c) => c.state === "error").length;
  s.box.dataset.state = running ? "running" : failed ? "error" : "done";
  const names = [...new Set(s.calls.map((c) => c.name))].join(", ");
  const n = s.calls.length;
  s.label.textContent = `${running ? "Using" : "Used"} ${n} tool${n === 1 ? "" : "s"} · ${names}` +
    (failed ? ` · ${failed} failed` : "");
  s.time.textContent = s.live && !running && s.t1 ? `${((s.t1 - s.t0) / 1000).toFixed(1)} s` : "";
}

function endStep() {
  const s = step;
  if (!s) return;
  step = null;
  for (const c of s.calls) if (c.state === "running") c.state = "stopped";
  drawStep(s);
  if (!s.user) setOpen(s, false);
}
$("thread").addEventListener("click", async (e) => {
  const b = e.target.closest(".code .copy, .copy-msg");
  if (!b) return;
  await copyText(b.classList.contains("copy-msg") ? b.closest(".msg").raw : b.closest(".code").querySelector("pre").textContent);
  b.textContent = "Copied";
  setTimeout(() => (b.textContent = "Copy"), 1500);
});

// -- log entries -------------------------------------------------------------------------------
function actions(m, raw) {
  m.raw = raw;
  const bar = el("div", "msg-actions");
  const b = el("button", "copy-msg", "Copy");
  b.type = "button";
  b.title = "Copy as Markdown";
  bar.append(b);
  m.append(bar);
}

function addUser(text, withCircuit, files = []) {
  for (const b of document.querySelectorAll("#thread .turn-action")) b.remove();
  const m = el("div", "msg user", text);
  state.lastUser = m;
  m.files = files.map((f) => ({ name: f.name, bytes: f.bytes ?? f.text.length }));
  if (files.length) {
    const box = el("div", "attach-chips");
    for (const f of files) box.append(chip(f.name, f.bytes ?? f.text.length));
    m.prepend(box);
  }
  if (withCircuit) m.append(el("div", "attached", withCircuit));
  actions(m, text);
  $("empty").hidden = true;
  put(m);
  avatarDue = true;
  scrollDown(true);
}

// The model's reasoning summary: live only, folded under "Thinking" until opened.
let thought = null;

function addThinking(text) {
  if (!thought) {
    const box = el("details", "thinking");
    box.append(el("summary", "muted small", "Thinking"), el("div", "thinking-body small"));
    put(box);
    thought = { box, raw: "" };
  }
  thought.raw += text;
  thought.box.lastChild.textContent = thought.raw;
  scrollDown();
}

// The reply being streamed: its words so far, redrawn once per frame with a caret; the
// whole message replaces it when it arrives.
let live = null;

function addDelta(text) {
  if (!live) {
    live = { m: el("div", "msg ai streaming"), raw: "", frame: 0 };
    put(live.m);
  }
  live.raw += text;
  if (live.frame) return;
  const cur = live;
  cur.frame = requestAnimationFrame(() => {
    cur.frame = 0;
    cur.m.innerHTML = markdown(cur.raw);
    (cur.m.lastElementChild || cur.m).append(el("span", "caret"));
    scrollDown();
  });
}

function endLive() {
  if (!live) return null;
  cancelAnimationFrame(live.frame);
  const m = live.m;
  live = null;
  return m;
}

function addText(text) {
  const streamed = endLive();
  const m = el("div", "msg ai");
  m.innerHTML = markdown(text);
  if (editor) {
    for (const pre of m.querySelectorAll(".code pre")) {
      if (/^(qasm|openqasm)/.test(pre.dataset.lang) || /^\s*OPENQASM/.test(pre.textContent)) {
        const b = loadButton(() => Promise.resolve(pre.textContent));
        pre.parentNode.querySelector(".code-head").append(b);
      }
    }
  }
  actions(m, text);
  if (streamed) streamed.replaceWith(m);
  else put(m);
  scrollDown();
}

// -- the circuit editor -----------------------------------------------------------------
function loadButton(getQasm) {
  const label = editor.loadLabel;
  const b = el("button", "linkish small load", label);
  b.type = "button";
  b.addEventListener("click", async (e) => {
    e.stopPropagation();
    b.disabled = true;
    try {
      await editor.load(await getQasm());
      b.textContent = "Inserted";
    } catch (err) {
      b.textContent = `Cannot load: ${err.message || err}`;
    } finally {
      b.disabled = false;
    }
  });
  return b;
}

// how the user message names the circuit it carries: the IDE's adapter says "the selected circuit"
const circuitWord = () => editor?.circuitWord;

function addNote(text, cls = "note") {
  put(el("div", `msg ${cls}`, text));
  scrollDown();
}

function addCall(ev) {
  const card = el("div", "card");
  const head = el("div", "card-head");
  head.append(el("span", "tool", ev.name), el("span", "args", summariseArgs(ev.input)));
  Object.assign(card, { tool: ev.name, input: ev.input, at: ev.at, extra: [], head });
  head.title = cardTitle(card);
  const status = el("span", "kind", "running");
  head.append(status);
  if (editor && ev.input && ev.input.circuit) head.append(loadButton(() => circuitQasm(ev.input.circuit)));
  const body = el("div", "card-body");
  body.append(el("pre", "", JSON.stringify(ev.input, null, 1)));
  head.addEventListener("click", () => card.classList.toggle("open"));
  card.append(head);
  card.status = status;
  card.body = body;
  card.append(body);
  put(card);
  const s = step;
  card.call = { name: ev.name, state: "running" };
  s.calls.push(card.call);
  s.live = !replaying;
  drawStep(s);
  state.cards.set(ev.id, card);
  state.pending = card;
  scrollDown();
}

function addResult(ev) {
  const card = state.cards.get(ev.id);
  if (!card) return;
  if (state.pending === card) state.pending = null;
  card.querySelector(".progress")?.remove();
  const r = parseResult(ev.text);
  if (card.call) {
    card.call.state = ev.error ? "error" : "done";
    if (step) {
      step.t1 = performance.now();
      drawStep(step);
    }
  }
  if (ev.error) {
    card.classList.add("failed");
    card.status.className = "kind error";
    card.status.textContent = /\[cancelled\]/.test(ev.text) ? "cancelled" : "error";
    const msg = String(ev.text).replace(/^Error executing tool \w+: /, "");
    card.insertBefore(el("div", "facts", msg), card.body);
  } else {
    const kind = r && r.exactness && r.exactness.kind;
    card.status.className = `kind ${kind || ""}`;
    card.status.textContent = kind || "done";
    const words = exactnessWords(r && r.exactness);
    if (words) {
      card.status.title = words;
      card.extra.push(words);
    }
    const f = el("div", "facts");
    if (r && typeof r === "object") {
      for (const [label, v] of (card.tool === "evaluate" && r.evaluation ? evaluateFacts(r) : facts(r))) {
        if (label === "exactness") continue;
        const s = el("span");
        s.innerHTML = `${esc(label)} <b>${esc(fmt(v))}</b>`;
        f.append(s);
      }
      if (r.run_id) f.append(el("span", "runid", `run ${r.run_id.slice(0, 8)}`));
      if (r.run_id && (r.counts || r.min || r.history)) f.append(dataButton(card, { run_id: r.run_id }));
      if (card.tool === "evaluate" && r.evaluation) {
        f.append(dataButton(card, { evaluations: evaluationIds(r) }, ["candidate", "reference"]));
      }
    }
    if (editor?.canInsert?.(card.tool)) f.append(insertButton(card, r));
    if (card.tool === "notebook_propose") f.replaceChildren();  // the proposal is drawn below the steps
    if (f.childNodes.length) card.insertBefore(f, card.body);
    if (card.tool === "notebook_propose" && editor?.proposal && r && r.proposal) put(editor.proposal(r, { replay: replaying }));
    if (card.tool === "leaderboard" && r && Array.isArray(r.rows)) card.insertBefore(leaderboardTable(r), card.body);
  }
  const took = card.at && ev.at ? ev.at - card.at : null;
  if (took != null) card.extra.push(`took ${took.toFixed(1)} s`);
  if (r && r.run_id) card.extra.push(`run ${r.run_id}`);
  card.head.title = cardTitle(card);
  card.body.prepend(details(card, r, took));
  card.body.append(el("pre", "", typeof r === "string" ? r : JSON.stringify(r, null, 1)));
  scrollDown();
}

// The expanded card's first lines: the exactness in words, the call's time, the full run id.
function details(card, r, took) {
  const box = el("div", "card-details small");
  const words = exactnessWords(r && r.exactness);
  if (words) box.append(el("div", "", words));
  const line = el("div", "muted");
  if (took != null) line.append(`took ${took.toFixed(1)} s`);
  if (r && r.run_id) {
    if (took != null) line.append(" · ");
    line.append("run ", el("code", "", r.run_id), " ");
    const b = el("button", "linkish small copy-run", "Copy");
    b.type = "button";
    b.addEventListener("click", async (e) => {
      e.stopPropagation();
      await copyText(r.run_id);
      b.textContent = "Copied";
      setTimeout(() => (b.textContent = "Copy"), 1500);
    });
    line.append(b);
  }
  if (line.childNodes.length) box.append(line);
  return box;
}

// A run or sweep card as notebook cells (the IDE only).
function insertButton(card, r) {
  const b = el("button", "linkish small insert", "Insert as cell");
  b.type = "button";
  b.addEventListener("click", async (e) => {
    e.stopPropagation();
    b.disabled = true;
    try {
      await editor.insert(card.tool, card.input || {}, r && typeof r === "object" ? r : null);
      b.textContent = "Inserted";
    } catch (err) {
      b.textContent = `Cannot insert: ${err.message || err}`;
    } finally {
      b.disabled = false;
    }
  });
  return b;
}

// -- data views: read from the store, never through the model ---------------------------
function dataButton(card, query, labels = []) {
  const b = el("button", "linkish small", "Show data");
  b.type = "button";
  b.addEventListener("click", async (e) => {
    e.stopPropagation();
    const open = card.querySelector(".views");
    if (open) { open.remove(); b.textContent = "Show data"; return; }
    b.disabled = true;
    try {
      const d = await api("/api/chat/data", query);
      const box = el("div", "views");
      for (const v of d.views) box.append(renderView(v, labels));
      if (!d.views.length) box.append(el("div", "muted small", "No stored data to plot for this run."));
      card.insertBefore(box, card.body);
      b.textContent = "Hide data";
    } catch (err) {
      card.insertBefore(el("div", "facts error", String(err.message || err)), card.body);
    } finally {
      b.disabled = false;
    }
  });
  return b;
}

function showProgress(ev) {
  const card = state.pending;
  if (!card) return;
  let p = card.querySelector(".progress");
  if (!p) {
    p = el("div", "progress");
    const bar = el("div", "bar");
    bar.append(el("i"));
    p.append(bar, el("span", "muted small"));
    card.insertBefore(p, card.body);
  }
  const bar = p.querySelector(".bar");
  const label = p.querySelector("span");
  if (ev.total) {
    bar.classList.remove("indeterminate");
    bar.firstChild.style.width = `${Math.min(100, (100 * ev.done) / ev.total).toFixed(1)}%`;
    label.textContent = `${ev.done} / ${ev.total}`;
  } else {
    bar.classList.add("indeterminate");
    label.textContent = "starting";
  }
  $("send").title = "Stop the job";
}

// -- turns -------------------------------------------------------------------------------------
// One button: Send, and Stop while a turn runs.
function setBusy(busy) {
  state.busy = busy;
  const b = $("send");
  b.classList.toggle("stop", busy);
  b.title = busy ? "Stop" : "Send (Enter)";
  b.setAttribute("aria-label", busy ? "Stop" : "Send");
  $("turn-status").textContent = busy ? "working..." : "";
  $("model").disabled = busy;  // a chat may switch models between turns
}

// -- the model picker: the models of ai.toml's usable providers ------------------------
let defaultModel = "";  // the picker starts empty; loadModels fills it

let picked = false;  // the person chose a model for the new chat before the list came
$("model").addEventListener("change", () => { picked = true; });

// `id` is "provider:model"; a chat from before ai.toml has a bare model id or an alias. A model no
// provider lists now gets an option of its own, for that chat only.
function setModel(id) {
  const sel = $("model");
  const bare = ALIASES[id] || id;
  for (const o of [...sel.options]) if (o.dataset.unlisted && o.value !== id) o.remove();
  const opt = [...sel.options].find((o) => o.value === id) || [...sel.options].find((o) => o.value.endsWith(`:${bare}`));
  if (opt) sel.value = opt.value;
  else {
    const o = new Option(modelLabel(bare.slice(bare.indexOf(":") + 1)), id);
    o.dataset.unlisted = "1";
    sel.append(o);
    sel.value = id;
  }
}

// Until a provider has passed Test, the composer gives way to a prompt that opens Settings.
function setupPrompt(show) {
  const form = $("composer");
  let box = $("setup-prompt");
  if (!show) { box?.remove(); form.hidden = false; return; }
  form.hidden = true;
  if (box) return;
  box = el("div", "setup-prompt");
  box.id = "setup-prompt";
  box.append(el("p", "muted small", "AI is not set up."));
  const b = el("button", "", "Set up AI…");
  b.type = "button";
  b.addEventListener("click", () => window.dispatchEvent(new Event("qtless:open-ai-settings")));  // the IDE opens Settings
  box.append(b);
  form.before(box);
}

async function loadModels() {
  try {
    const cfg = await api("/api/ai/providers");
    const sel = $("model");
    const keep = state.id !== null || picked ? sel.value : null;
    setupPrompt(cfg.ready === false);
    sel.replaceChildren(...cfg.providers.filter((p) => p.usable && p.verified !== false)
      .flatMap((p) => p.models.map((m) => new Option(modelLabel(m, p.name), `${p.name}:${m}`))));
    const def = [...sel.options].find((o) => o.value === cfg.default)
      || [...sel.options].find((o) => o.value.endsWith(`:${cfg.default_model}`));
    defaultModel = def ? def.value : cfg.default_model;
    setModel(keep || defaultModel);
  } catch (e) { /* the built-in list stays */ }
}

// -- retry and edit: the last turn is replaced, branching from before it ---------------
function turnButton(m, label, fn) {
  const b = el("button", "copy-msg turn-action", label);
  b.type = "button";
  b.addEventListener("click", (e) => { e.stopPropagation(); if (!state.busy) fn(); });
  m.querySelector(".msg-actions")?.append(b);
}

function markLastTurn() {
  const u = state.lastUser;
  if (!u || !u.isConnected || !state.id) return;
  turnButton(u, "Edit", () => editLast(u));
  let reply = null;
  for (let n = u.nextElementSibling; n; n = n.nextElementSibling) if (n.matches(".msg.ai")) reply = n;
  if (reply) turnButton(reply, "Retry", () => replaceLast(u.raw));
}

function replaceLast(text) {
  const u = state.lastUser;
  state.lastFiles = u.files;
  while (u.nextSibling) u.nextSibling.remove();
  u.remove();
  state.editorSent = null;  // the server sends the editor's circuit again on a replaced turn
  send(text, true);
}

function editLast(u) {
  const box = el("div", "msg user editing");
  const t = el("textarea");
  t.value = u.raw;
  t.rows = Math.min(10, u.raw.split("\n").length + 1);
  const row = el("div", "edit-row");
  const cancel = el("button", "secondary small", "Cancel");
  const save = el("button", "small", "Send");
  cancel.type = save.type = "button";
  row.append(cancel, save);
  box.append(t, row);
  u.replaceWith(box);
  t.focus();
  cancel.addEventListener("click", () => box.replaceWith(u));
  const go = () => {
    const text = t.value.trim();
    if (!text || state.busy) return;
    box.replaceWith(u);
    replaceLast(text);
  };
  save.addEventListener("click", go);
  t.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); go(); }
    if (e.key === "Escape") cancel.click();
  });
}

// A replaced turn (replace) sends no files: the server keeps the ones of the turn it replaces.
async function send(text, replace = false, files = []) {
  // in the IDE the message carries the notebook, which holds the selected circuit
  const notebook = editor?.notebook?.() || undefined;
  const reports = editor?.reports?.() || [];  // what became of notebook proposals
  const qasm = editor && !notebook ? editor.qasm() : undefined;
  const sent = notebook ? JSON.stringify(notebook) : qasm;
  const changed = editor && sent !== state.editorSent;
  addUser(text, !changed ? "" : notebook ? `+ the notebook (${notebook.cells.length} cells)`
    : qasm.trim() ? `+ ${circuitWord()} (${qasm.trim().split("\n").length} lines)` : `+ ${editor.emptyWord}`,
    replace ? state.lastFiles || [] : files);
  if (changed) state.editorSent = sent;
  setBusy(true);
  const t0 = performance.now();
  try {
    const r = await fetch("/api/chat/send", {
      method: "POST", headers: { "Content-Type": "application/json" },
      // the first message creates the chat, in the project named in the empty state if any
      body: JSON.stringify(Object.assign(state.id ? { id: state.id, message: text, editor: qasm, notebook, replace }
        : { message: text, editor: qasm, notebook, project: $("project").value.trim() },
        { model: $("model").value },
        files.length ? { attachments: files } : {}, reports.length ? { proposals: reports } : {})),
    });
    await readEvents(r, t0);
  } catch (e) {
    addNote(String(e.message || e), "err error");
  } finally {
    setBusy(false);
    refreshSummary();
    loadChats();
  }
}

// A turn's server-sent events, handled as they arrive.
async function readEvents(r, t0) {
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `HTTP ${r.status}`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let k;
    while ((k = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, k);
      buf = buf.slice(k + 2);
      if (chunk.startsWith("data: ")) handle(JSON.parse(chunk.slice(6)));
    }
    $("turn-status").textContent = `working... ${((performance.now() - t0) / 1000).toFixed(0)} s`;
  }
}

// Follows a turn that was already running when the chat was opened: a reload, another
// tab, or a chat picked in the sidebar. Its events come again from the turn's start.
async function attach(id) {
  setBusy(true);
  try {
    const r = await fetch("/api/chat/attach", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }),
    });
    if (r.status === 409) {  // it ended, and this server no longer has it: the store has it all
      setBusy(false);
      state.id = null;
      return openChat(id);
    }
    await readEvents(r, performance.now());
  } catch (e) {
    addNote(String(e.message || e), "err error");
  } finally {
    if (state.id === id) {
      setBusy(false);
      refreshSummary();
      loadChats();
    }
  }
}

function handle(ev) {
  switch (ev.type) {
    case "chat": started(ev); break;
    case "text_delta": addDelta(ev.text); break;
    case "thinking": addThinking(ev.text || ""); break;
    case "text": addText(ev.text); break;
    case "tool_call": addCall(ev); break;
    case "tool_result": addResult(ev); break;
    case "progress": showProgress(ev); break;
    case "error": addNote(ev.message, "err error"); break;
    case "notice": addNote(ev.message); break;  // the history was shortened to fit the model
    case "done": {
      endStep();
      const cut = endLive(); // a stopped turn leaves its words as they were
      if (cut) { cut.classList.remove("streaming"); cut.querySelector(".caret")?.remove(); }
      const bits = [`${ev.seconds} s`];
      if (ev.cost_usd != null) bits.push(`$${ev.cost_usd.toFixed(3)}`);
      else if (ev.turns) bits.push("price unknown");  // calls made to a model with no price
      if (ev.stopped) bits.unshift("stopped");
      addNote(bits.join(" · "));
      markLastTurn();
      break;
    }
  }
}

// -- project summary -------------------------------------------------------------------------
async function refreshSummary() {
  if (!state.project) return;
  let s;
  try {
    s = await api("/api/chat/project", { name: state.project });
  } catch (e) {
    $("chat-summary").textContent = String(e.message || e);
    return;
  }
  const box = $("chat-summary");
  box.className = "";
  box.replaceChildren();
  box.append(el("h3", "", s.name), el("div", "goal small muted", s.goal || "no goal set"),
    el("div", "small", `${s.runs} run${s.runs === 1 ? "" : "s"}`));
  const list = (title, items, render) => {
    if (!items || !items.length) return;
    box.append(el("h3", "", title));
    const ul = el("ul");
    for (const it of items) ul.append(render(it));
    box.append(ul);
  };
  const runItem = (r) => {
    const li = el("li");
    li.innerHTML = `<span class="kind ${esc(r.exactness || "")}">${esc(r.exactness || "?")}</span> ` +
      `<b>${esc(r.value == null ? "-" : fmt(r.value))}</b> <span class="muted">${esc(r.observable || "shots")}</span>` +
      `<div class="runid">${esc(r.method || "")} · run ${esc(r.run_id.slice(0, 8))}</div>`;
    return li;
  };
  list("Best (lowest) per observable", s.best, runItem);
  list("Latest runs", s.latest, runItem);
  list("Open questions", s.open_questions, (n) => el("li", "", n.text));
  list("Conclusions", s.conclusions, (n) => el("li", "", n.text));
}

async function loadProjects() {
  try {
    const { projects } = await api("/api/chat/projects");
    $("projects").replaceChildren(...projects.map((p) => {
      const o = el("option");
      o.value = p.name;
      o.label = `${p.runs} runs${p.goal ? " · " + p.goal.slice(0, 40) : ""}`;
      return o;
    }));
  } catch {
    // the list only offers names; a chat can start without it
  }
}

function started(c) {
  state.id = c.id;
  state.project = c.project;
  $("chat-title").textContent = c.title;
  $("chat-title").title = `project ${c.project}`;
  refreshSummary();
  if (sidebar) {
    history.replaceState(null, "", `#chat=${c.id}`);
    loadChats();
  }
  editor?.started?.(c.id);
}

// The composer grows with its text up to 40% of the window.
function fit() {
  const t = $("message");
  t.style.height = "auto";
  t.style.height = `${Math.min(t.scrollHeight, innerHeight * 0.4)}px`;
}

function submit(text) {
  text = text.trim();
  if (!text || state.busy) return;
  $("message").value = "";
  fit();
  const files = state.files;
  state.files = [];
  drawFiles();
  send(text, false, files);
}

// -- attachments: .qasm, .json or .txt files go in front of the message ------------------
const ATTACH_MAX = 4, ATTACH_CHARS = 100_000;

function kb(n) {
  return n < 1000 ? `${n} B` : `${(n / 1000).toFixed(1)} kB`;
}

function chip(name, bytes, onRemove) {
  const c = el("span", "attach-chip");
  c.title = `${name} · ${kb(bytes)}`;
  c.append(el("span", "attach-name", name), el("span", "muted", kb(bytes)));
  if (onRemove) {
    const x = el("button", "attach-remove");
    x.type = "button";
    x.innerHTML = icon("x");
    x.setAttribute("aria-label", `Remove ${name}`);
    x.title = `Remove ${name}`;
    x.addEventListener("click", onRemove);
    c.append(x);
  }
  return c;
}

function drawFiles() {
  const box = $("attachments");
  box.replaceChildren(...state.files.map((f, k) => chip(f.name, f.text.length, () => {
    state.files.splice(k, 1);
    drawFiles();
    $("message").focus();
  })));
  box.hidden = !state.files.length;
}

function attachProblem(msg) {
  $("turn-status").textContent = msg;
  setTimeout(() => { if ($("turn-status").textContent === msg) $("turn-status").textContent = ""; }, 4000);
}

async function addFiles(list) {
  for (const f of list) {
    if (!/\.(qasm|json|txt)$/i.test(f.name)) { attachProblem(`${f.name}: attach .qasm, .json or .txt files`); continue; }
    if (state.files.length >= ATTACH_MAX) { attachProblem(`at most ${ATTACH_MAX} files`); break; }
    const text = f.size > 4 * ATTACH_CHARS ? null : await f.text();
    if (text === null || text.length > ATTACH_CHARS) { attachProblem(`${f.name} is over 100 kB`); continue; }
    state.files.push({ name: f.name, text });
  }
  drawFiles();
  $("message").focus();
}

$("attach").addEventListener("click", () => $("attach-input").click());
$("attach-input").addEventListener("change", (e) => {
  addFiles([...e.target.files]);
  e.target.value = "";
});
// drop files on the chat panel only, so the notebook keeps its own drops
const dropZone = $("chat-panel");
const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
dropZone.addEventListener("dragover", (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  dropZone.classList.add("dropping");
});
dropZone.addEventListener("dragleave", (e) => {
  if (!dropZone.contains(e.relatedTarget)) dropZone.classList.remove("dropping");
});
dropZone.addEventListener("drop", (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  dropZone.classList.remove("dropping");
  addFiles([...e.dataTransfer.files]);
});

async function stop() {
  try {
    const r = await api("/api/chat/cancel", { id: state.id });
    $("turn-status").textContent = r.cancelled === "job" ? "stopping the job..." : r.cancelled === "turn" ? "stopping..." : "";
  } catch (err) {
    addNote(String(err.message || err), "err error");
  }
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  if (!state.busy) return submit($("message").value);
  stop();
});

$("message").addEventListener("input", fit);
$("message").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (!state.busy) submit($("message").value);
  }
});

for (const b of document.querySelectorAll("#empty [data-prompt]")) {
  b.addEventListener("click", () => submit(b.dataset.prompt));
}

// -- saved chats: a dropdown under the chat title ----
const sidebar = $("chat-list") ? { chats: [], menu: null } : null;

function reset() {
  endLive();
  step = null;
  thought = null;
  Object.assign(state, { id: null, project: null, cards: new Map(), pending: null, editorSent: null, lastUser: null, files: [] });
  drawFiles();
  avatarDue = false;
  $("thread").replaceChildren();
  editor?.reset?.();
  $("empty").hidden = false;
  $("chat-title").textContent = "New chat";
  $("chat-title").title = "";
  picked = false;
  setModel(defaultModel);
  $("chat-summary").className = "muted small";
  $("chat-summary").textContent = "Start a conversation to see its project.";
}

function dayGroup(iso) {
  const day = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((day(new Date()) - day(new Date(iso))) / 86400000);
  return days <= 0 ? "Today" : days === 1 ? "Yesterday" : days <= 7 ? "Previous 7 days" : "Older";
}

async function loadChats() {
  if (!sidebar) return;
  try {
    sidebar.chats = (await api("/api/chat/list")).chats;
  } catch (e) {
    $("chat-list").replaceChildren(el("div", "muted small", String(e.message || e)));
    return;
  }
  renderChats();
}

function renderChats() {
  const q = $("chat-search").value.trim().toLowerCase();
  const shown = sidebar.chats.filter((c) => !q || c.title.toLowerCase().includes(q));
  const list = $("chat-list");
  list.replaceChildren();
  if (!shown.length) list.append(el("div", "muted small none", q ? "No chats match." : "No chats yet."));
  let group = null;
  for (const c of shown) {
    const g = dayGroup(c.updated_at);
    if (g !== group) list.append(el("h3", "", (group = g)));
    const item = el("div", "chat-item");
    if (c.id === state.id) item.setAttribute("aria-current", "true");
    const open = el("button", "chat-open", c.title);
    open.type = "button";
    open.title = `${c.title}\nproject ${c.project} · ${c.model}`;
    open.addEventListener("click", () => openChat(c.id));
    const more = el("button", "chat-more", "⋯");
    more.type = "button";
    more.setAttribute("aria-label", `More for ${c.title}`);
    more.addEventListener("click", (e) => { e.stopPropagation(); showMenu(item, c); });
    item.append(open, more);
    list.append(item);
  }
}

function closeMenu() {
  sidebar?.menu?.remove();
  if (sidebar) sidebar.menu = null;
}

function showMenu(item, c) {
  const again = sidebar.menu && sidebar.menu.parentNode === item;
  closeMenu();
  if (again) return;
  const menu = el("div", "chat-menu");
  menu.setAttribute("role", "menu");
  const add = (label, fn, cls = "") => {
    const b = el("button", cls, label);
    b.type = "button";
    b.setAttribute("role", "menuitem");
    b.addEventListener("click", (e) => { e.stopPropagation(); closeMenu(); fn(); });
    menu.append(b);
  };
  add("Rename", () => renameChat(item, c));
  add("Delete", () => deleteChat(c), "danger");
  item.append(menu);
  sidebar.menu = menu;
}

function renameChat(item, c) {
  const input = el("input", "chat-rename");
  input.value = c.title;
  input.setAttribute("aria-label", "Chat title");
  item.replaceChildren(input);
  input.focus();
  input.select();
  let done = false;
  const finish = async (save) => {
    if (done) return;
    done = true;
    const title = input.value.trim();
    if (save && title && title !== c.title) {
      try {
        const r = await api("/api/chat/rename", { id: c.id, title });
        if (c.id === state.id) $("chat-title").textContent = r.title;
      } catch (e) {
        addNote(String(e.message || e), "err error");
      }
    }
    loadChats();
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); finish(true); }
    if (e.key === "Escape") finish(false);
  });
  input.addEventListener("blur", () => finish(true));
}

async function deleteChat(c) {
  if (!confirm(`Delete "${c.title}"? Its runs stay in project ${c.project}.`)) return;
  try {
    await api("/api/chat/delete", { id: c.id });
  } catch (e) {
    addNote(String(e.message || e), "err error");
    return;
  }
  if (c.id === state.id) newChat();
  loadChats();
}

function newChat() {
  if (state.busy) return;
  reset();
  history.replaceState(null, "", location.pathname);
  renderChats();
  closeSidebar();
  $("message").focus();
}

// Redraws a saved chat from its turns: the same events the page saw live.
async function openChat(id) {
  if (state.busy || id === state.id) return closeSidebar();
  let h;
  try {
    h = await api("/api/chat/history", { id });
  } catch (e) {
    addNote(String(e.message || e), "err error");
    return;
  }
  reset();
  replaying = true;
  const running = h.running ? h.turns[h.turns.length - 1] : null;  // its events come from attach
  for (const t of h.turns) {
    const ed = t.events.find((e) => e.type === "editor"), nbe = t.events.find((e) => e.type === "notebook");
    addUser(t.message, nbe ? `+ the notebook (${nbe.cells} cells)` : ed ? `+ ${circuitWord()} (${ed.lines} lines)` : "",
      t.events.filter((e) => e.type === "attachment"));
    if (t === running) break;
    for (const ev of t.events) if (!["editor", "notebook", "attachment", "proposals"].includes(ev.type)) handle(ev);
    const pr = t.events.find((e) => e.type === "proposals");
    if (pr) editor?.reported?.(pr.reports);
    endStep();
  }
  replaying = false;
  started(h.chat);
  if (running) attach(h.chat.id);
  else markLastTurn();
  setModel(h.chat.model);
  scrollDown(true);
  closeSidebar();
}

function closeSidebar() {
  document.body.classList.remove("sidebar-open");
  $("sidebar-toggle")?.setAttribute("aria-expanded", "false");
}

if (sidebar) {
  $("new-chat").addEventListener("click", newChat);
  $("chat-search").addEventListener("input", renderChats);
  document.addEventListener("click", (e) => {
    closeMenu();
    if (!e.target.closest("#sidebar, #sidebar-toggle")) closeSidebar();  // a tap beside the slid-over list
  });
  $("sidebar-toggle").addEventListener("click", () => {
    const open = document.body.classList.toggle("sidebar-open");
    $("sidebar-toggle").setAttribute("aria-expanded", String(open));
  });
  const m = /#chat=([0-9a-f]+)/.exec(location.hash);
  if (m) openChat(m[1]).then(() => !state.id && history.replaceState(null, "", location.pathname));
  loadChats();
}

// -- keyboard shortcuts: Shift+Esc focuses the composer; Esc, from inside the chat, stops the
// running turn. Nothing else, so the IDE keeps its own keys. Capture phase, and the stop ends
// the event: the IDE's own Escape ("Leave editor", which counts the message box as an editor)
// listens on the bubble and would take it first.
function focusComposer() {
  const t = $("message");
  t.focus();
  t.setSelectionRange(t.value.length, t.value.length);
}

document.addEventListener("keydown", (e) => {
  if (e.isComposing || e.defaultPrevented) return;
  if (e.key === "Escape" && e.shiftKey) {
    e.preventDefault();
    return focusComposer();
  }
  if (e.key === "Escape" && state.busy && e.target.closest?.("#chat-panel")) {
    e.preventDefault();
    e.stopPropagation();
    stop();
  }
}, true);

setBusy(false);
loadProjects();
loadModels();
window.addEventListener("qtless:ai-settings", loadModels);  // AI → Settings… saved (the IDE's AI pane)

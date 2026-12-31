// Search runs: a tab in the notebook column (id "search", AI → Search runs…) where the person
// launches an autonomous search run, follows it, stops it and reviews its decisions. It reads and
// writes /api/search/*, which wraps the search MCP tools one to one, so a refused start or an
// already-reviewed decision shows the tool's own "[code] message / Next:" text. While the tab is open
// and the shown run is queued or running, the view refreshes every 3 s. Opened with no run picked, it
// shows the newest run with decisions to review (else the newest run); such rows carry a count badge.
import { api } from "../shared/api.js";
import { esc } from "../shared/dom.js";
import { money } from "./spend.js";

const ID = "search";
const POLL_MS = 3000;
const LIVE = ["queued", "running"];
const ratio = x => (x == null ? "—" : x.toFixed(4));

const FORM = `
<form class="search-form" novalidate>
  <h2>Launch a search run</h2>
  <label class="wide"><span>Goal</span><textarea name="goal" rows="2">find a recipe that beats QAOA on MaxCut at the same depth</textarea></label>
  <label><span>Project</span><input name="project" value="search" spellcheck="false"></label>
  <label><span>Suite</span><input name="suite" value="3reg-small" spellcheck="false"></label>
  <label><span>p</span><input name="p" type="number" value="1" min="1" step="1"></label>
  <label><span>Dollar cap</span><input name="max_dollars" type="number" value="2" min="0" step="0.5"></label>
  <label><span>Hours</span><input name="max_hours" type="number" value="2" min="0" step="0.5"></label>
  <label><span>Rounds</span><input name="max_rounds" type="number" value="10" min="1" step="1"></label>
  <label><span>Stall after</span><input name="stall_rounds" type="number" value="3" min="1" step="1"></label>
  <label><span>Effort</span><select name="effort"><option value="">ai.toml's</option><option>low</option>
    <option>medium</option><option>high</option><option>xhigh</option><option>max</option></select></label>
  <div class="search-actions"><button type="submit" class="primary">Launch</button>
    <span class="muted">The model is ai.toml's default. A run spends money up to its dollar cap.</span></div>
</form>
<p class="search-err" role="alert" hidden></p>
<section class="search-runs"></section>
<section class="search-run"></section>`;

function leaderboard(split, board) {
  const rows = board?.rows || [];
  if (!rows.length) return `<h3>Ranked, ${split}</h3><p class="muted">Nothing evaluated yet.</p>`;
  const body = rows.map(r => {
    const vs = r.vs_reference || {};
    const d = vs.mean_d != null ? `${vs.mean_d >= 0 ? "+" : ""}${vs.mean_d.toFixed(4)} ± ${(vs.se ?? 0).toFixed(4)}` : "—";
    return `<tr><td>${esc(r.name)}</td><td class="num">${ratio(r.mean_ratio)}</td><td class="num">${ratio(r.worst_ratio)}</td>` +
      `<td class="num">${d}</td><td>${esc(r.status)}${r.not_distinguishable ? " ≈" : ""}</td></tr>`;
  }).join("");
  return `<h3>Ranked, ${split}</h3><table class="search-table"><thead><tr><th>candidate</th><th>mean ratio</th>` +
    `<th>worst</th><th>vs reference</th><th>status</th></tr></thead><tbody>${body}</tbody></table>`;
}

function decisionItem(d, run) {
  const review = d.to_review
    ? `<div class="search-actions"><button type="button" data-act="accept" data-id="${d.id}">Accept</button>` +
      `<button type="button" data-act="overturn" data-id="${d.id}">Overturn…</button></div>`
    : `<p class="muted">${d.reviewed ? `Reviewed by ${esc(d.reviewed.by)}` : d.author === "ai" ? "" : `Decided by ${esc(d.author)}`}</p>`;
  const against = ["keep", "discard"].includes(d.suggested?.verdict) && d.suggested.verdict !== d.verdict;
  return `<li class="search-decision${d.to_review ? " open" : ""}" data-decision="${d.id}" data-sr="${esc(run)}">` +
    `<p><b>${esc(d.verdict)}</b> ${esc(d.candidate)}${d.parent ? ` <span class="muted">from ${esc(d.parent)}</span>` : ""}` +
    ` <span class="muted">#${d.id} · ${esc(d.author)}</span></p>` +
    `<p>${esc(d.reason)}</p>` +
    (d.suggested?.verdict ? `<p class="muted${against ? " against" : ""}">Suggested: ${esc(d.suggested.verdict)}` +
      `${d.suggested.why ? ` (${esc(d.suggested.why)})` : ""}</p>` : "") +
    (d.diff?.length ? `<p class="muted search-wrap">Changes: ${esc(d.diff.join(", "))}</p>` : "") +
    `<p class="muted search-wrap">Evidence: ${esc((d.evidence || []).join(", ") || "none")}</p>${review}</li>`;
}

export function createSearch({ shell, host, askText, doc = document }) {
  let el = null, runs = [], shown = null, timer = null, busy = false, again = false, pollErr = false;
  const say = text => shell.status.set("left", text);

  function error(e) {
    const p = el?.querySelector(".search-err");
    if (!p) return;
    p.hidden = !e;
    p.textContent = e ? e.message || String(e) : "";
  }

  function renderRuns() {
    const box = el.querySelector(".search-runs");
    if (!runs.length) { box.innerHTML = '<h2>Runs</h2><p class="muted">No search runs yet.</p>'; return; }
    box.innerHTML = `<h2>Runs</h2><table class="search-table"><thead><tr><th>run</th><th>project</th><th>status</th>` +
      `<th>rounds</th><th>spend</th><th>to review</th></tr></thead><tbody>` +
      runs.map(r => `<tr data-sr="${esc(r.id)}" class="${r.id === shown?.id ? "on" : ""}" tabindex="0">` +
        `<td>${esc(r.id)}</td><td>${esc(r.project)}</td><td>${esc(r.status)}</td><td class="num">${r.rounds}</td>` +
        `<td class="num">${money(r.spend ?? 0)}</td><td class="num${r.to_review ? " todo" : ""}">${r.to_review ? `<span title="decisions to review">${r.to_review}</span>` : 0}</td></tr>`).join("") + "</tbody></table>";
  }

  function renderRun(decisions) {
    const box = el.querySelector(".search-run");
    const r = shown;
    if (!r) { box.innerHTML = ""; return; }
    const caps = r.caps_left || {};
    const notes = (r.notes || []).filter(n => n && typeof n === "object");
    box.innerHTML = `<h2>Run ${esc(r.id)} <span class="search-status s-${esc(r.status)}">${esc(r.status)}</span></h2>` +
      `<p class="search-wrap">${esc(r.goal)}</p>` +
      `<p class="muted">Project ${esc(r.project)} · suite ${esc(r.suite)} · p = ${r.p} · ${esc(r.model)} · ` +
      `rounds ${r.rounds} of ${r.max_rounds} · spent ${money(r.spend ?? 0)} of ${money(r.max_dollars)} · ` +
      `left ${money(caps.dollars)}, ${(caps.hours ?? 0).toFixed(2)} h, ${caps.rounds ?? 0} rounds</p>` +
      (LIVE.includes(r.status) ? `<div class="search-actions"><button type="button" data-act="stop"` +
        `${r.stop_requested ? " disabled" : ""}>${r.stop_requested ? "Stopping…" : "Stop run"}</button></div>` : "") +
      (r.stop_reason ? `<p class="muted search-wrap">Ended: ${esc(r.stop_reason)}</p>` : "") +
      (r.report ? `<h3>Report</h3><p class="search-report">${esc(r.report)}</p>` : "") +
      leaderboard("dev", r.ranked?.dev) + leaderboard("held_out", r.ranked?.held_out) +
      (notes.length ? `<h3>Rounds</h3><ol class="search-notes">${notes.map(n => `<li class="search-wrap">` +
        `${esc(n.note)}${n.failed ? ` <span class="search-failed">(failed: ${esc(n.failed)})</span>` : ""}</li>`).join("")}</ol>` : "") +
      `<h3>Decisions <span class="muted">${r.to_review} to review</span></h3>` +
      (decisions.length ? `<ul class="search-decisions">${decisions.map(d => decisionItem(d, r.id)).join("")}</ul>`
        : '<p class="muted">No decisions yet.</p>');
  }

  async function refresh() {
    if (!el) return;
    if (busy) { again = true; return; }  // an action's refresh waits for the one in flight
    busy = true;
    try {
      runs = (await api("/api/search/runs")).runs;
      // nothing picked yet: the newest run with decisions to review, else the newest run
      const id = shown?.id && runs.some(r => r.id === shown.id) ? shown.id : (runs.find(r => r.to_review) ?? runs[0])?.id;
      const status = id ? await api("/api/search/status", { run: id }) : null;
      const decisions = id ? (await api("/api/search/review", { run: id })).decisions : [];
      if (!el) return;  // closed meanwhile
      shown = status;
      if (pollErr) { pollErr = false; error(null); }  // a good refresh clears a poll's error, not an action's
      renderRuns();
      renderRun(decisions);
      if (!el.hidden) say(shown ? `search run ${shown.id}: ${shown.status}` : "search runs");
    } catch (e) {
      error(e);
      pollErr = !!el;
    } finally {
      busy = false;
      if (again) { again = false; refresh(); } else schedule();
    }
  }

  function schedule() {
    clearTimeout(timer);
    timer = null;
    if (el && !el.hidden && shown && LIVE.includes(shown.status)) timer = setTimeout(refresh, POLL_MS);
  }

  async function act(fn) {
    error(null);
    pollErr = false;
    try { await fn(); } catch (e) { error(e); }
    await refresh();
  }

  function launch(form) {
    const f = Object.fromEntries(new FormData(form));
    const num = k => (f[k] === "" ? undefined : Number(f[k]));
    const body = { project: f.project.trim(), goal: f.goal.trim(), suite: f.suite.trim(), p: num("p"),
                   max_dollars: num("max_dollars"), max_hours: num("max_hours"), max_rounds: num("max_rounds"),
                   stall_rounds: num("stall_rounds"), effort: f.effort };
    for (const k of Object.keys(body)) if (body[k] === undefined || (body[k] === "" && !["project", "goal"].includes(k))) delete body[k];  // search_start refuses an empty one
    const btn = form.querySelector("button.primary");
    btn.disabled = true;  // one start at a time
    return act(async () => {
      const r = await api("/api/search/start", body);
      shown = { id: r.id };
    }).finally(() => { btn.disabled = false; });
  }

  function build() {
    el = doc.createElement("div");
    el.className = "search-view";
    el.hidden = true;
    el.innerHTML = FORM;
    el.querySelector("form").addEventListener("submit", e => { e.preventDefault(); launch(e.target); });
    el.addEventListener("click", async e => {
      const row = e.target.closest("tr[data-sr]");
      if (row) { shown = { id: row.dataset.sr }; error(null); refresh(); return; }
      const b = e.target.closest("button[data-act]");
      if (!b || !shown) return;
      const run = b.closest("[data-sr]")?.dataset.sr ?? shown.id, decision = Number(b.dataset.id);
      if (b.dataset.act === "stop") act(() => api("/api/search/stop", { run }));
      else if (b.dataset.act === "accept") act(() => api("/api/search/review", { run, decision, action: "accept" }));
      else if (b.dataset.act === "overturn") {
        const reason = await askText(doc, "Overturn the decision", "Why (kept with your decision)", "", { ok: "Overturn" });
        if (reason) act(() => api("/api/search/review", { run, decision, action: "overturn", reason }));
      }
    });
    el.addEventListener("keydown", e => {
      const row = e.target.closest?.("tr[data-sr]");
      if (row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); row.click(); }
    });
    host.querySelector(":scope > .pane-empty")?.remove();
    host.append(el);
  }

  shell.tabs.onActivate(id => {
    if (!el) return;
    el.hidden = id !== ID;
    if (id === ID) { say("search runs"); refresh(); } else schedule();
  });
  shell.tabs.onClose(id => {
    if (id !== ID || !el) return;
    clearTimeout(timer);
    timer = null;
    el.remove();
    el = null;
    shown = null;
  });

  function open() {
    if (!el) build();
    shell.tabs.add({ id: ID, title: "Search runs" });  // activates it, which refreshes
  }

  return { open, refresh };
}

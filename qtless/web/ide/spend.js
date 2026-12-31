// AI spend: today and this month in the status bar, and AI → Spend…, a table by day,
// model and chat. Both read GET /api/ai/spend, the status bar only its totals (?totals=1).
// The status refreshes on load, every 30 s and when the window regains focus; the AI pane
// calls refresh() when a turn ends. A server that refuses AI to this machine shows "AI: unavailable".

import { esc } from "../shared/dom.js";

export function money(x) {
  if (x == null) return "—";
  if (x > 0 && x < 0.005) return "<$0.01";
  return `$${x.toFixed(2)}`;
}

const num = n => n.toLocaleString("en-US");

function capsLine(d) {
  const cap = (name, v, spent) => (v == null ? `no ${name} cap`
    : `${name} cap ${money(v)}${spent >= v ? " (reached)" : ""}`);
  return `${cap("daily", d.caps.daily, d.today)} · ${cap("monthly", d.caps.monthly, d.month)}`;
}

function table(title, rows, label) {
  if (!rows.length) return "";
  const body = rows.map(r => `<tr><td>${esc(label(r))}</td><td class="num">${num(r.calls)}</td>` +
    `<td class="num">${num(r.input_tokens)}</td><td class="num">${num(r.output_tokens)}</td>` +
    `<td class="num">${num(r.cache_read_tokens)}</td><td class="num">${num(r.cache_write_tokens)}</td>` +
    `<td class="num">${money(r.usd)}${r.unknown ? " *" : ""}</td></tr>`).join("");
  return `<h3>${title}</h3><table class="spend-table"><thead><tr><th></th><th>calls</th><th>input</th>` +
    `<th>output</th><th>cache read</th><th>cache write</th><th>cost</th></tr></thead><tbody>${body}</tbody></table>`;
}

export function createSpend({ shell, doc = document, openNote }) {
  let last = null;

  function show(d) {
    const btn = doc.createElement("button");
    btn.type = "button";
    btn.className = "status-spend";
    btn.dataset.run = "ai.spend";
    const bits = [`AI ${money(d.today)} today`, `${money(d.month)} this month`];
    if (d.unknown) bits.push("price unknown");
    if (d.config_error) bits.push("ai.toml error");
    else if ((d.caps.daily != null && d.today >= d.caps.daily) || (d.caps.monthly != null && d.month >= d.caps.monthly))
      bits.push("cap reached");
    btn.textContent = bits.join(" · ");
    btn.title = d.config_error || `${capsLine(d)}. Open AI → Spend…`;
    shell.status.set("right", btn);
  }

  function unavailable(why) {
    const span = doc.createElement("span");
    span.className = "status-spend";
    span.textContent = "AI: unavailable";
    span.title = why || "The server does not offer AI to this machine.";
    shell.status.set("right", span);
  }

  async function refresh(full = false) {
    try {
      const r = await fetch(full ? "/api/ai/spend" : "/api/ai/spend?totals=1");
      if (r.status === 403) { unavailable((await r.json().catch(() => ({}))).error); return null; }
      if (!r.ok) return null;
      const d = await r.json();
      show(d);
      if (full) last = d;
      return d;
    } catch {
      return null;  // the server is away; keep what is shown
    }
  }

  async function open() {
    const d = (await refresh(true)) || last;
    if (!d) { openNote(doc, "Spend", '<p class="muted">Spend could not be read from the server.</p>'); return; }
    const month = new Date().toLocaleString("en-US", { month: "long", year: "numeric" });
    const html = `<p>${money(d.today)} today · ${money(d.month)} in ${esc(month)}</p>` +
      `<p class="muted">${esc(capsLine(d))}. Caps and prices are set in ~/.config/qtless/ai.toml.</p>` +
      (d.config_error ? `<p class="spend-error">${esc(d.config_error)}</p>` : "") +
      (d.by_day.length ? "" : '<p class="muted">Nothing spent this month.</p>') +
      table("By day", d.by_day, r => r.key) +
      table("By model", d.by_model, r => r.key) +
      table("By chat", d.by_chat, r => r.title) +
      (d.unknown ? '<p class="muted">* includes calls to a model with no known price (tokens only).</p>' : "");
    openNote(doc, "Spend", html);
  }

  refresh();
  setInterval(() => refresh(), 30000);
  window.addEventListener("focus", () => refresh());
  return { refresh, open };
}

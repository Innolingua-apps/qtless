// AI → Settings…: reads GET /api/ai/providers and saves through POST /api/ai/settings,
// which writes ai.toml (the last hand-written file is kept as ai.toml.bak). It edits the default
// model, effort, the two caps and the providers (Edit, Remove, Add provider from a preset; a
// rename takes the provider's saved key along); prices are shown as read (edited in the file). A key typed here goes to POST /api/ai/key and is
// never read back: no key ever reaches the page. Fetch models lists an unsaved provider's models
// (POST /api/ai/test with {entry, key?}). Test (POST /api/ai/test) lists the provider's
// models and makes one turn that must call a tool; a pass fires "qtless:ai-settings" and marks the
// provider "tested ✓" (any change to its settings or key shows "not tested" again).
// A save fires "qtless:ai-settings" so the AI pane's chat refreshes its model picker.
import { modal } from "./palette.js";
import { icon } from "./icons.js";
import { api } from "../shared/api.js";
import { esc } from "../shared/dom.js";
import { ALIASES, modelLabel } from "../shared/models.js";


// <option>s for every usable provider's models ("provider:model"), the default selected
function fillModels(doc, sel, cfg) {
  const opts = cfg.providers.filter(p => p.usable).flatMap(p => p.models.map(m => {
    const o = new Option(modelLabel(m, p.name), `${p.name}:${m}`);
    o.dataset.model = m;
    return o;
  }));
  sel.replaceChildren(...opts);
  const cur = opts.find(o => o.value === cfg.default) || opts.find(o => o.dataset.model === cfg.default_model);
  if (cur) sel.value = cur.value;
}

// Add provider's starting points; key_env "" is a server that needs no key
const PRESETS = {
  anthropic: { label: "Anthropic", name: "anthropic", kind: "anthropic", base_url: "", key_env: null,
    models: Object.values(ALIASES) },
  openai: { label: "OpenAI", name: "openai", kind: "openai", base_url: "https://api.openai.com/v1", key_env: null, models: ["gpt-5.1"] },
  bedrock: { label: "Amazon Bedrock", name: "bedrock", kind: "bedrock", base_url: "", key_env: null, region: "us-east-1",
    aws_profile: "", models: Object.values(ALIASES).map(m => `anthropic.${m}`) },
  ollama: { label: "Ollama (local)", name: "ollama", kind: "openai", base_url: "http://localhost:11434/v1", key_env: "", models: [] },
  other: { label: "Other OpenAI-compatible", name: "", kind: "openai", base_url: "", key_env: null, models: [] },
};

// what POST /api/ai/settings takes for a provider of the view; `was` keeps its saved key with it
const entryOf = p => ({ name: p.name, kind: p.kind, models: p.models, base_url: p.base_url || null,
  key_env: p.key_env ?? null, workspace_id: p.workspace_id ?? null, context: p.context ?? null,
  region: p.region ?? null, aws_profile: p.aws_profile ?? null, was: p.name });

// the editor for a provider (`was` set) or a new one
function editorHtml(e, was) {
  const opt = (v, cur) => `<option value="${v}"${v === cur ? " selected" : ""}>${v}</option>`;
  return '<div class="set-editor">' +
    `<h3>${was ? `Edit ${esc(was)}` : "Add provider"}</h3><div class="set-grid">` +
    (was ? "" : '<label for="ed-preset">Start from</label><select id="ed-preset">' +
      Object.entries(PRESETS).map(([k, v]) => `<option value="${k}">${esc(v.label)}</option>`).join("") + "</select>") +
    `<label for="ed-name">Name</label><input id="ed-name" spellcheck="false" value="${esc(e.name)}">` +
    `<label for="ed-kind">Kind</label><select id="ed-kind">${opt("anthropic", e.kind)}${opt("openai", e.kind)}${opt("bedrock", e.kind)}</select>` +
    `<label for="ed-url" class="ed-api">Base URL</label><input id="ed-url" class="ed-api" spellcheck="false" placeholder="the API's default" value="${esc(e.base_url || "")}">` +
    `<label for="ed-region" class="ed-bedrock">AWS region</label><input id="ed-region" class="ed-bedrock" spellcheck="false" placeholder="us-east-1" value="${esc(e.region || "")}">` +
    `<label for="ed-profile" class="ed-bedrock">AWS profile</label><input id="ed-profile" class="ed-bedrock" spellcheck="false" ` +
    `placeholder="none: a Bedrock API key, else the default AWS credentials" value="${esc(e.aws_profile || "")}">` +
    '<label for="ed-env" class="ed-openai">Key variable</label><span class="ed-openai">' +
    `<input id="ed-env" spellcheck="false" placeholder="OPENAI_API_KEY" value="${esc(e.key_env || "")}"> ` +
    `<label><input type="checkbox" id="ed-nokey"${e.key_env === "" ? " checked" : ""}> needs no key</label></span>` +
    `<label for="ed-models">Models</label><input id="ed-models" spellcheck="false" placeholder="model ids, comma separated" value="${esc(e.models.join(", "))}">` +
    `<label for="ed-key">Key</label><input id="ed-key" type="password" autocomplete="off" spellcheck="false" placeholder="${was ? "keep the current key" : "paste a key (optional)"}">` +
    '</div><div class="set-test"><button type="button" class="ed-fetch">Fetch models</button><span class="fetch-result" role="status"></span></div>' +
    '<div class="model-chips"></div><p class="ed-err set-warn" role="alert"></p>' +
    '<div class="modal-foot"><button type="button" class="ed-cancel">Cancel</button><button type="button" class="ed-save">Save provider</button></div></div>';
}

// a provider's entry: its kind, models, key status and a write-only key field
function providerItem(p) {
  const field = p.usable && p.key.source !== "none needed"
    ? `<div class="set-key"><input type="password" autocomplete="off" spellcheck="false" placeholder="paste a key"` +
      ` aria-label="API key for ${esc(p.name)}"><button type="button" class="key-save">Save key</button>` +
      (p.key.source === "saved in Settings" ? '<button type="button" class="key-clear">Remove saved key</button>' : "") +
      '</div><span class="key-msg set-warn" role="alert"></span>'
    : "";
  const test = p.usable ? '<div class="set-test"><button type="button" class="key-test">Test</button>' +
    `<span class="test-state">${testState(p)}</span><span class="test-result" role="status"></span></div>` : "";
  const edit = '<span class="set-edit"><button type="button" class="p-edit">Edit</button>' +
    '<button type="button" class="p-remove">Remove</button></span>';
  return `<li data-p="${esc(p.name)}">${edit}<b>${esc(p.name)}</b> <span class="muted">${esc(p.kind)}${p.base_url ? " · " + esc(p.base_url) : ""}` +
    `${p.region ? " · " + esc(p.region) : ""}${p.aws_profile ? " · profile " + esc(p.aws_profile) : ""}</span><br>` +
    `<span class="muted">${p.models.map(esc).join(", ")}</span><br><span class="key-line">${keyLine(p)}</span>${field}${test}</li>`;
}

// whether the provider passed Test with its current settings and key (chat and search need one that has)
const testState = p => (p.verified ? '<span class="test-ok">tested ✓</span>' : '<span class="muted">not tested</span>');

// a Test result: each step's outcome, or the error and what to do
function testResult(r) {
  if (r.ok) {
    const [reach, tools] = r.steps;
    return `<span class="test-ok">✓ connected</span> <span class="muted">${esc(reach.detail)}, ${reach.ms} ms · ` +
      `${esc(tools.detail)}, ${tools.ms} ms</span>`;
  }
  const [what, next] = String(r.error).split("\nNext: ");
  return `<span class="set-warn">✗ ${esc(what)}</span>${next ? `<br><span class="muted">${esc(next)}</span>` : ""}`;
}

function keyLine(p) {
  if (!p.usable) return `<span class="set-warn">${esc(p.why)}</span>`;
  return p.key.found ? `key: found (${esc(p.key.source)})`
    : `<span class="set-warn">no key</span> — ${esc(p.key.how)}`;
}

export function createSettings({ doc = document, onSaved = () => {} }) {
  let cfg = null;

  async function load() {
    try { cfg = await api("/api/ai/providers"); } catch { return null; }
    return cfg;
  }

  // POST /api/ai/settings (updates) or /api/ai/key ({provider, key}; "" removes it); the reply is
  // the providers view, without keys. Returns null, or the error message.
  async function save(path, body) {
    try { cfg = await api(path, body); } catch (e) { return e.message; }
    window.dispatchEvent(new Event("qtless:ai-settings"));
    onSaved(cfg);
    return null;
  }
  const saveKey = (provider, key) => save("/api/ai/key", { provider, key });
  // POST /api/ai/test: the reply, or {ok: false, error} when the server refuses
  const testProvider = async (body) => { try { return await api("/api/ai/test", body); } catch (e) { return { ok: false, error: e.message }; } };

  async function open() {
    if (doc.querySelector(".ide-modal.ide-settings")) return;
    const c = await load();
    const back0 = doc.activeElement;
    const { back, box } = modal(doc, "ide-note ide-settings", "AI settings");
    const cap = v => (v == null ? "" : String(v));
    box.innerHTML = `<div class="modal-head"><h2>AI settings</h2><button type="button" class="pane-x" aria-label="Close" title="Close (Escape)">${icon("x")}</button></div>` +
      '<form class="modal-body" novalidate>' +
      (c ? `<p class="muted small">${esc(c.path)}</p>` : "") +
      (c?.config_error ? `<p class="spend-error">${esc(c.config_error)}</p><p class="muted">Fix the file by hand; saving here would overwrite it.</p>` : "") +
      '<div class="set-grid">' +
      '<label for="set-default">Default model</label><select id="set-default"></select>' +
      '<label for="set-effort">Effort</label><select id="set-effort"></select>' +
      '<label for="set-daily">Daily cap ($)</label><input id="set-daily" type="number" min="0" step="0.01" placeholder="no cap">' +
      '<label for="set-monthly">Monthly cap ($)</label><input id="set-monthly" type="number" min="0" step="0.01" placeholder="no cap">' +
      "</div>" +
      (c ? "<h3>Providers</h3><ul class=\"set-providers\">" + c.providers.map(providerItem).join("") + "</ul>" +
        '<p><button type="button" class="p-add">Add provider</button></p><div class="set-edit-slot"></div>' : "") +
      (c && Object.keys(c.prices).length ? "<h3>Prices ($ per million tokens)</h3><ul class=\"set-providers\">" +
        Object.entries(c.prices).map(([m, p]) => `<li>${esc(m)}: ${Object.entries(p).map(([k, v]) => `${esc(k)} ${v}`).join(", ")}</li>`).join("") + "</ul>" : "") +
      '<p class="muted small">Prices are edited in the file; a save does not keep comments. ' +
      "A key saved here stays on this machine in a file only you can read, and is never shown again.</p>" +
      '<p class="ask-err" role="alert"></p>' +
      '<div class="modal-foot"><button type="button" class="cancel">Cancel</button><button type="submit" class="primary">Save</button></div></form>';
    const $ = id => box.querySelector(id);
    const err = $(".ask-err");
    if (c) {
      fillModels(doc, $("#set-default"), c);
      $("#set-effort").replaceChildren(...c.efforts.map(e => new Option(e, e)));
      $("#set-effort").value = c.effort;
      $("#set-daily").value = cap(c.budget.daily);
      $("#set-monthly").value = cap(c.budget.monthly);
    } else {
      err.textContent = "Settings could not be read from the server.";
    }
    if (!c || c.config_error) {
      $(".primary").disabled = true;
      box.querySelectorAll(".p-edit, .p-remove, .p-add").forEach(b => { b.disabled = true; });
    }
    const close = () => { back.remove(); if (back0?.isConnected) back0.focus(); };
    $(".pane-x").addEventListener("click", close);
    $(".cancel").addEventListener("click", close);
    back.addEventListener("pointerdown", e => { if (e.target === back) close(); });
    box.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); close(); } });
    const list = $(".set-providers");
    const keyAction = async (li, key) => {
      const msg = await saveKey(li.dataset.p, key);
      if (msg) { li.querySelector(".key-msg").textContent = msg; return; }
      const p = cfg.providers.find(x => x.name === li.dataset.p);
      if (p) li.outerHTML = providerItem(p);
      list.querySelector(`li[data-p="${CSS.escape(li.dataset.p)}"] input`)?.focus();
    };
    const runTest = async (li, btn) => {
      const out = li.querySelector(".test-result");
      btn.disabled = true;
      btn.textContent = "Testing…";
      out.textContent = "";
      try {
        const d = await testProvider({ provider: li.dataset.p });
        out.innerHTML = testResult(d);
        if (d.ok) {
          window.dispatchEvent(new Event("qtless:ai-settings"));
          const p = (await load())?.providers.find(x => x.name === li.dataset.p);
          if (p) li.querySelector(".test-state").innerHTML = testState(p);
        }
      } catch {
        out.innerHTML = testResult({ ok: false, error: "the server did not answer" });
      } finally {
        btn.disabled = false;
        btn.textContent = "Test";
      }
    };
    // the providers list and the default model after providers changed; an unsaved pick is kept
    const rerender = () => {
      list.innerHTML = cfg.providers.map(providerItem).join("");
      const pick = $("#set-default").value;
      fillModels(doc, $("#set-default"), cfg);
      if ([...$("#set-default").options].some(o => o.value === pick)) $("#set-default").value = pick;
    };
    const slot = $(".set-edit-slot");
    const openEditor = was => {
      const p = was && cfg.providers.find(x => x.name === was);
      slot.innerHTML = editorHtml(p ? entryOf(p) : { ...PRESETS.anthropic, name: freeName("anthropic") }, was);
      const ed = slot.firstElementChild, q = sel => ed.querySelector(sel);
      const kind = () => {
        const k = q("#ed-kind").value;
        ed.querySelectorAll(".ed-openai").forEach(x => { x.hidden = k !== "openai"; });
        ed.querySelectorAll(".ed-bedrock").forEach(x => { x.hidden = k !== "bedrock"; });
        ed.querySelectorAll(".ed-api").forEach(x => { x.hidden = k === "bedrock"; });  // its region names the endpoint
      };
      const nokey = () => { q("#ed-env").disabled = q("#ed-nokey").checked; };
      kind();
      nokey();
      q("#ed-kind").addEventListener("change", kind);
      q("#ed-nokey").addEventListener("change", nokey);
      q("#ed-preset")?.addEventListener("change", () => {
        const v = PRESETS[q("#ed-preset").value];
        q("#ed-name").value = v.name ? freeName(v.name) : "";
        q("#ed-kind").value = v.kind;
        q("#ed-url").value = v.base_url;
        q("#ed-region").value = v.region || "";
        q("#ed-profile").value = v.aws_profile || "";
        q("#ed-env").value = v.key_env || "";
        q("#ed-nokey").checked = v.key_env === "";
        q("#ed-models").value = v.models.join(", ");
        ed.querySelector(".model-chips").replaceChildren();
        kind();
        nokey();
      });
      const read = () => {
        const openai = q("#ed-kind").value === "openai", bedrock = q("#ed-kind").value === "bedrock";
        return { name: q("#ed-name").value.trim(), kind: q("#ed-kind").value,
          models: q("#ed-models").value.split(/[\s,]+/).filter(Boolean),
          base_url: bedrock ? null : q("#ed-url").value.trim() || null,
          region: bedrock ? q("#ed-region").value.trim() || null : null,
          aws_profile: bedrock ? q("#ed-profile").value.trim() || null : null,
          key_env: !openai ? null : q("#ed-nokey").checked ? "" : (q("#ed-env").value.trim() || null),
          workspace_id: p?.workspace_id ?? null, context: p?.context ?? null, ...(was ? { was } : {}) };
      };
      q(".ed-fetch").addEventListener("click", async () => {
        const btn = q(".ed-fetch"), out = q(".fetch-result"), chips = ed.querySelector(".model-chips");
        btn.disabled = true;
        out.textContent = "Fetching…";
        chips.replaceChildren();
        try {
          const d = await testProvider({ entry: read(), key: q("#ed-key").value.trim() || undefined, fetch_only: true });
          if (!d.ok) { out.innerHTML = testResult(d); return; }
          out.textContent = d.models.length ? `${d.models.length} models; click one to add or drop it` : "the server does not list its models";
          chips.replaceChildren(...d.models.slice(0, 200).map(m => {
            const b = doc.createElement("button");
            b.type = "button";
            b.className = "model-chip";
            b.textContent = m;
            return b;
          }));
        } catch {
          out.innerHTML = testResult({ ok: false, error: "the server did not answer" });
        } finally {
          btn.disabled = false;
        }
      });
      ed.querySelector(".model-chips").addEventListener("click", e => {
        const m = e.target.closest(".model-chip")?.textContent;
        if (!m) return;
        const have = read().models;
        q("#ed-models").value = (have.includes(m) ? have.filter(x => x !== m) : [...have, m]).join(", ");
      });
      q(".ed-cancel").addEventListener("click", () => { slot.replaceChildren(); });
      q(".ed-save").addEventListener("click", async () => {
        const e = read(), key = q("#ed-key").value.trim();
        const others = cfg.providers.filter(x => x.name !== was).map(entryOf);
        const msg = await saveProviders(was ? cfg.providers.map(x => (x.name === was ? e : entryOf(x))) : [...others, e]);
        if (msg) { q(".ed-err").textContent = msg; return; }
        if (key) {
          const kmsg = await saveKey(e.name, key);
          if (kmsg) { rerender(); q(".ed-err").textContent = `Saved the provider, but not its key: ${kmsg}`; return; }
        }
        slot.replaceChildren();
        rerender();
      });
      q("#ed-name").focus();
    };
    const freeName = base => {
      let n = base, i = 2;
      while (cfg.providers.some(p => p.name === n)) n = `${base}-${i++}`;
      return n;
    };
    // POST the providers; removing the default's provider moves the default to the first one left
    const saveProviders = providers => {
      const body = { providers };
      const head = cfg.default.includes(":") ? cfg.default.split(":")[0] : null;
      if (head && !providers.some(p => p.name === head || p.was === head)) body.default = `${providers[0].name}:${providers[0].models[0]}`;
      return save("/api/ai/settings", body);
    };
    $(".p-add")?.addEventListener("click", () => openEditor(null));
    list?.addEventListener("click", e => {
      const li = e.target.closest("li[data-p]");
      if (e.target.closest(".p-edit")) openEditor(li.dataset.p);
      else if (e.target.closest(".p-remove")) {
        const btn = e.target.closest(".p-remove");
        if (!btn.classList.contains("armed")) {  // a second click removes: the saved key goes with it
          btn.classList.add("armed");
          btn.textContent = "Remove, with its saved key?";
          return;
        }
        const left = cfg.providers.filter(x => x.name !== li.dataset.p).map(entryOf);
        const note = msg => { (li.querySelector(".test-result") || li.querySelector(".key-line")).textContent = msg; };
        if (!left.length) { note("Keep at least one provider."); return; }
        saveProviders(left).then(msg => {
          if (msg) { note(msg); return; }
          slot.replaceChildren();
          rerender();
        });
      } else if (e.target.closest(".key-test")) runTest(li, e.target.closest(".key-test"));
      else if (e.target.closest(".key-save")) {
        const key = li.querySelector("input").value.trim();
        if (key) keyAction(li, key);
        else li.querySelector(".key-msg").textContent = "Paste the key first.";
      } else if (e.target.closest(".key-clear")) keyAction(li, "");
    });
    list?.addEventListener("keydown", e => {  // Enter in a key field saves that key, not the form
      if (e.key === "Enter" && e.target.matches(".set-key input")) {
        e.preventDefault();
        e.target.closest("li").querySelector(".key-save").click();
      }
    });
    $("form").addEventListener("submit", async e => {
      e.preventDefault();
      const amount = el => {
        if (el.value.trim() === "") return el.validity.badInput ? el.value : null;
        return Number(el.value);
      };
      const msg = await save("/api/ai/settings", { default: $("#set-default").value, effort: $("#set-effort").value,
        daily: amount($("#set-daily")), monthly: amount($("#set-monthly")) });
      if (msg) { err.textContent = msg; return; }
      close();
    });
    $("#set-default").focus();
  }

  return { open, load };
}

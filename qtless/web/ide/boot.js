// The IDE's code is one module graph: if any file of it fails to download (a network change aborts every
// request in flight), the browser drops the whole graph and never retries, which leaves a blank page. A
// classic script before the module: on that failure the page reloads, a few times within a minute (counted
// per tab), then says what happened and offers a Reload instead of looping.
(() => {
  const KEY = "qtless.boot", TRIES = 3, WITHIN = 60000;
  const tries = () => {
    try { const r = JSON.parse(sessionStorage.getItem(KEY)); return r && Date.now() - r.at < WITHIN ? r.n : 0; } catch { return 0; }
  };
  function giveUp() {
    if (!document.body) { addEventListener("DOMContentLoaded", giveUp); return; }
    const box = document.createElement("div");
    box.className = "boot-failed";
    box.setAttribute("role", "alert");
    const p = document.createElement("p");
    p.textContent = "The IDE could not load: part of it failed to download (the network may have changed).";
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = "Reload";
    b.addEventListener("click", () => { try { sessionStorage.removeItem(KEY); } catch { /* nothing kept */ } location.reload(); });
    box.append(p, b);
    document.body.prepend(box);
  }
  // a module script's error event: its graph failed to download (errors thrown while it runs go elsewhere)
  addEventListener("error", e => {
    if (!(e.target instanceof HTMLScriptElement) || e.target.type !== "module") return;
    const n = tries();
    try { sessionStorage.setItem(KEY, JSON.stringify({ n: n + 1, at: Date.now() })); } catch { giveUp(); return; }  // no counter, no retries
    if (n < TRIES) setTimeout(() => location.reload(), 300 * (n + 1));
    else giveUp();
  }, true);
})();

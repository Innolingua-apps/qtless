// AI → Search runs… opens the Search tab; its form shows the search_start defaults; a
// refused start shows the tool's error; a run launched on the tiny suite (2 rounds) moves to stopped
// with its ranked tables; Accept on a decision reviewed meanwhile shows the error and refreshes; Overturn
// with a reason brings the count to 0; reopened, the view shows the newest run with decisions to review
// and marks such rows; polling stops once the run has ended and when the tab closes; no
// window scroll at 1280x800 and 1920x1080; light and dark contrast. Run against a server on the scripted
// search brain, whose home holds the tiny suite and whose ai.toml prices the default model cheaply:
//   H=$(mktemp -d); printf '[prices]\n"claude-sonnet-5-5" = {input = 1, output = 1}\n' > $H.toml
//   QTLESS_HOME=$H python -c 'from qtless import store, suites; suites.create(store.Store(), {"suite": 1,
//     "name": "tiny", "graphs": {"kind": "ring", "n": [4, 5, 6, 6]}, "held_out": 0.5})'
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=search QTLESS_AI_CONFIG=$H.toml QTLESS_HOME=$H python -m qtless.server --port 8016 &
//   BASE=http://127.0.0.1:8016 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_search_check.js
// needs: fake=search suite toml=cheap
const { launch, watchErrors, checker, contrast, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";


const { check, results } = checker();
const V = ".search-view";

(async () => {
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error" && !/status of 400|ERR_FAILED/.test(m.text())) errors.push(m.text()); });
  watchErrors(page, errors);
  let polls = 0;
  page.on("request", r => { if (r.url().includes("/api/search/status")) polls++; });
  await page.goto(`${BASE}/ide.html`);
  await page.waitForSelector("#menus [role=menuitem]", { timeout: 10000 });

  // AI → Search runs…
  await page.locator("#menus [role=menuitem]", { hasText: /^AI$/ }).click();
  await page.locator("[role=menuitem]", { hasText: "Search runs…" }).click();
  await page.waitForSelector(`${V}:not([hidden])`, { timeout: 5000 });
  check("AI → Search runs… opens the Search tab",
    (await page.textContent('.tab[aria-selected="true"]')).includes("Search runs"));
  const val = n => page.inputValue(`${V} [name=${n}]`);
  const defaults = [await val("suite"), await val("p"), await val("max_dollars"), await val("max_hours"),
                    await val("max_rounds"), await val("stall_rounds")];
  check("the form shows the search_start defaults", defaults.join() === "3reg-small,1,2,2,10,3", defaults.join());
  check("effort defaults to ai.toml's", (await page.inputValue(`${V} [name=effort]`)) === "");
  // the runs list renders after its fetch; until then the section is empty
  await page.waitForSelector(`${V} .search-runs h2`, { timeout: 5000 }).catch(() => {});
  check("no runs yet", (await page.textContent(`${V} .search-runs`)).includes("No search runs yet"));

  // an emptied Goal is sent and refused, not replaced by the default; Launch is disabled meanwhile
  await page.fill(`${V} [name=project]`, "search-check");
  await page.fill(`${V} [name=suite]`, "tiny");
  await page.fill(`${V} [name=goal]`, "");
  await page.route("**/api/search/start", async route => { await new Promise(r => setTimeout(r, 600)); route.continue(); });
  await page.click(`${V} button.primary`);
  check("Launch is disabled while a start is in flight", await page.isDisabled(`${V} button.primary`));
  await page.waitForSelector(`${V} .search-err:not([hidden])`, { timeout: 5000 });
  await page.unroute("**/api/search/start");
  check("an emptied Goal is refused", /goal/.test(await page.textContent(`${V} .search-err`)), await page.textContent(`${V} .search-err`));
  // the error shows first; Launch comes back once the runs list has refreshed
  await page.waitForSelector(`${V} button.primary:not([disabled])`, { timeout: 5000 }).catch(() => {});
  check("Launch is enabled again", await page.isEnabled(`${V} button.primary`));
  await page.fill(`${V} [name=goal]`, "find a recipe that beats QAOA on MaxCut at the same depth");
  await page.fill(`${V} [name=project]`, "");
  await page.click(`${V} button.primary`);
  await page.waitForFunction(v => /project/.test(document.querySelector(`${v} .search-err`)?.textContent || ""), V, { timeout: 5000 })
    .then(() => check("an emptied Project is refused", true), () => check("an emptied Project is refused", false));
  await page.fill(`${V} [name=project]`, "search-check");

  // a refused start: p = 0
  await page.fill(`${V} [name=project]`, "search-check");
  await page.fill(`${V} [name=suite]`, "tiny");
  await page.fill(`${V} [name=p]`, "0");
  await page.click(`${V} button.primary`);
  await page.waitForSelector(`${V} .search-err:not([hidden])`, { timeout: 5000 });
  const err = await page.textContent(`${V} .search-err`);
  check("a refused start shows the tool's error", /^\[\w+\]/.test(err) && /Next:/.test(err), err.replace(/\n/g, " / "));

  // a launch on the tiny suite, 2 rounds
  await page.fill(`${V} [name=p]`, "1");
  await page.fill(`${V} [name=max_rounds]`, "2");
  await page.selectOption(`${V} [name=effort]`, "low");
  await page.fill(`${V} [name=goal]`, "a long goal ".repeat(40).trim());
  await page.click(`${V} button.primary`);
  await page.waitForFunction(v => /queued|running/.test(document.querySelector(`${v} .search-status`)?.textContent || ""), V, { timeout: 5000 })
    .then(() => check("the launched run shows as queued or running", true),
          async () => check("the launched run shows as queued or running", false, await page.textContent(V)));
  check("the error is cleared", await page.isHidden(`${V} .search-err`));
  await page.waitForFunction(v => document.querySelector(`${v} .search-status`)?.textContent === "stopped", V, { timeout: 120000 })
    .then(() => check("progress moves to stopped", true),
          async () => check("progress moves to stopped", false, (await page.textContent(`${V} .search-run`)).slice(0, 300)));
  const runText = await page.textContent(`${V} .search-run`);
  check("rounds 2 of 2", runText.includes("rounds 2 of 2"), runText.slice(0, 200));
  check("the round cap is the stop reason", runText.includes("round cap: 2 rounds"));
  const effort = (await (await page.request.get(`${BASE}/api/search/runs`)).json()).runs[0].id;
  const st = await (await page.request.post(`${BASE}/api/search/status`, { data: { run: effort } })).json();
  check("the run has the chosen effort", st.effort === "low", st.effort);
  const ranked = await page.$$eval(`${V} .search-run .search-table tbody td:first-child`, t => t.map(x => x.textContent));
  check("the ranked tables list both candidates", ranked.includes("ma") && ranked.includes("qaoa"), ranked.join());
  check("two decisions to review", (await page.$$(`${V} .search-decision.open`)).length === 2);
  await page.screenshot({ path: `${OUT}/ide_search.png` });

  // an error from a failed poll clears on the next good refresh
  let failOnce = true;
  await page.route("**/api/search/status", route => { if (failOnce) { failOnce = false; route.abort(); } else route.continue(); });
  await page.click(`${V} .search-runs tbody tr`);
  await page.waitForSelector(`${V} .search-err:not([hidden])`, { timeout: 5000 });
  check("a failed poll shows its error", true);
  await page.locator("#menus [role=menuitem]", { hasText: /^AI$/ }).click();
  await page.locator("[role=menuitem]", { hasText: "Search runs…" }).click();  // refreshes without clearing
  await page.waitForSelector(`${V} .search-err[hidden]`, { state: "attached", timeout: 5000 })
    .then(() => check("the next good refresh clears it", true), () => check("the next good refresh clears it", false));
  await page.unroute("**/api/search/status");

  // polling stops once the run has ended
  let before = polls;
  await page.waitForTimeout(4000);
  check("no polling after the run ended", polls === before, `${polls - before} polls`);

  // Accept on a decision reviewed meanwhile (another client): the error shows and the list refreshes
  const run = (await (await page.request.get(`${BASE}/api/search/runs`)).json()).runs[0].id;
  const first = Number(await page.getAttribute(`${V} .search-decision.open`, "data-decision"));
  const r = await page.request.post(`${BASE}/api/search/review`, { data: { run, decision: first, action: "accept" } });
  check("another client accepts a decision", r.ok());
  await page.click(`${V} .search-decision[data-decision="${first}"] button[data-act=accept]`);
  await page.waitForSelector(`${V} .search-err:not([hidden])`, { timeout: 5000 });
  check("accepting it again shows the error", /already reviewed/.test(await page.textContent(`${V} .search-err`)),
    await page.textContent(`${V} .search-err`));
  await page.waitForFunction(v => document.querySelectorAll(`${v} .search-decision.open`).length === 1, V, { timeout: 5000 })
    .then(() => check("and the list refreshes", true), () => check("and the list refreshes", false));

  // Overturn with a reason: a human decision, nothing left to review
  await page.click(`${V} .search-decision.open button[data-act=overturn]`);
  await page.fill(".ide-ask input", "keep the baseline for comparison");
  await page.click(".ide-ask button.primary");
  await page.waitForFunction(v => document.querySelectorAll(`${v} .search-decision.open`).length === 0, V, { timeout: 5000 })
    .then(() => check("Overturn brings the count to 0", true), () => check("Overturn brings the count to 0", false));
  const decisions = await page.textContent(`${V} .search-decisions`);
  check("the person's decision is listed with its reason", decisions.includes("human") && decisions.includes("keep the baseline"));
  check("the runs table says 0 to review", (await page.textContent(`${V} .search-runs tbody tr`)).trim().endsWith("0"));

  // no window scroll; the long goal wraps
  for (const [w, h] of [[1280, 800], [1920, 1080]]) {
    await page.setViewportSize({ width: w, height: h });
    const ok = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
      document.documentElement.scrollHeight <= innerHeight && document.querySelector("#notebook").scrollWidth <=
      document.querySelector("#notebook").clientWidth);
    check(`no window or sideways scroll at ${w}x${h}`, ok);
  }
  await page.setViewportSize({ width: 1280, height: 800 });
  for (const theme of ["light", "dark", "midnight"]) {
    await page.evaluate(t => { document.documentElement.dataset.theme = t; }, theme);
    const pairs = await page.evaluate(v => {
      const bg = getComputedStyle(document.querySelector(".center")).backgroundColor;
      const panel = getComputedStyle(document.querySelector(`${v} .search-decision`)).backgroundColor;
      const c = s => getComputedStyle(document.querySelector(s)).color;
      return [[c(`${v} h2`), bg], [c(`${v} .search-runs td`), bg], [c(`${v} .muted`), bg],
              [c(`${v} .search-status`), bg], [c(`${v} .search-decision p`), panel], [c(`${v} .search-decision .muted`), panel]];
    }, V);
    const worst = Math.min(...pairs.map(([f, b]) => contrast(f, b)));
    check(`contrast ${theme}`, worst >= 4.5, worst.toFixed(2));
  }

  // no status polls once the tab is switched away from or closed, while a run is live
  await page.fill(`${V} [name=project]`, "search-check2");
  await page.fill(`${V} [name=goal]`, "a second goal");
  await page.fill(`${V} [name=max_rounds]`, "2");
  await page.click(`${V} button.primary`);
  await page.waitForFunction(v => /queued|running/.test(document.querySelector(`${v} .search-status`)?.textContent || ""), V, { timeout: 5000 });
  const others = await page.$$('.tab:not([data-id="search"])');
  console.log(`other tabs: ${others.length}`);
  if (others.length) {
    await others[0].click();
    await page.waitForTimeout(500);
    before = polls;
    await page.waitForTimeout(3800);
    check("no polling while another tab is shown", polls === before, `${polls - before} polls`);
    await page.click('.tab[data-id="search"]');
    await page.waitForSelector(`${V}:not([hidden])`);
  }
  await page.click('.tab[data-id="search"] .tab-x');
  await page.waitForTimeout(500);
  before = polls;
  await page.waitForTimeout(3800);
  check("no polling after the tab is closed", polls === before, `${polls - before} polls`);

  // closing the tab stops the view
  check("closing the tab removes the view", (await page.$(V)) === null);

  // reopened with nothing picked, the view shows the newest run that has decisions to review, not
  // a newer run with none, and the runs table marks the rows that have decisions to review
  const stopped = async id => { for (let i = 0; i < 240; i++) {
    const s = await (await page.request.post(`${BASE}/api/search/status`, { data: { run: id } })).json();
    if (!["queued", "running"].includes(s.status)) return s; await page.waitForTimeout(500); } };
  const older = (await (await page.request.get(`${BASE}/api/search/runs`)).json()).runs[0].id;
  await stopped(older);
  const started = await (await page.request.post(`${BASE}/api/search/start`, { data: {
    goal: "a third goal", project: "search-check3", suite: "tiny", p: 1, max_rounds: 2 } })).json();
  const newest = started.run ?? started.id;
  await stopped(newest);
  for (const d of (await (await page.request.post(`${BASE}/api/search/review`, { data: { run: newest } })).json()).decisions)
    if (d.to_review) await page.request.post(`${BASE}/api/search/review`, { data: { run: newest, decision: d.id, action: "accept" } });
  const counts = Object.fromEntries((await (await page.request.get(`${BASE}/api/search/runs`)).json()).runs.map(r => [r.id, r.to_review]));
  check("the newest run has nothing to review and the older one has", counts[newest] === 0 && counts[older] > 0, JSON.stringify(counts));
  await page.locator("#menus [role=menuitem]", { hasText: /^AI$/ }).click();
  await page.locator("[role=menuitem]", { hasText: "Search runs…" }).click();
  await page.waitForSelector(`${V} .search-run h2`, { timeout: 5000 });
  const opened = await page.textContent(`${V} .search-run h2`);
  check("the reopened view shows the run with decisions to review", opened.includes(older), opened);
  check("its decisions have Accept buttons", (await page.$$(`${V} .search-decision button[data-act=accept]`)).length > 0);
  const marked = await page.$$eval(`${V} .search-runs tr[data-sr]`, rows => rows.map(r => [r.dataset.sr, !!r.querySelector("td.todo")]));
  check("rows with decisions to review are marked, others not",
    marked.every(([id, m]) => m === (counts[id] > 0)), JSON.stringify(marked));
  for (const theme of ["light", "dark", "midnight"]) {
    await page.evaluate(t => { document.documentElement.dataset.theme = t; }, theme);
    const [f, b] = await page.evaluate(v => { const e = document.querySelector(`${v} td.todo span`);
      return [getComputedStyle(e).color, getComputedStyle(e).backgroundColor]; }, V);
    check(`the to-review mark has contrast in ${theme}`, contrast(f, b) >= 4.5, contrast(f, b).toFixed(2));
  }
  await page.screenshot({ path: `${OUT}/ide_search_review.png` });
  check("no console errors", errors.length === 0, errors.join(" | "));
  await browser.close();
  const failed = results.filter(x => !x).length;
  console.log(failed ? `${failed} FAILED` : `all ${results.length} passed`);
  process.exit(failed ? 1 : 0);
})();

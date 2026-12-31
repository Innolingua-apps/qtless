// Notebook proposals in the IDE. With the scripted provider in "propose" mode the model
// proposes a circuit cell and a sweep over it: the pane shows the proposal and the notebook ghost
// cells; Reject leaves the notebook as it was and the next message reports it; Apply inserts the
// cells and runs the sweep, and the next message reports the run; an edit shows its old and new
// text side by side; with Auto-apply on a proposal applies itself, but one that deletes waits; a
// reopened chat shows what became of its proposals; a proposal sets a circuit's symbol values and its
// run cell gives the value at them. Light and dark screenshots.
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=propose QTLESS_HOME=/tmp/h QTLESS_WORKSPACE=/tmp/ws python -m qtless.server --port 8021 &
//   BASE=http://127.0.0.1:8021 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_proposals_check.js
// needs: fake=propose
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const { check, results } = checker();

(async () => {
  const browser = await launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  page.on("dialog", d => d.accept());
  const sent = [];
  page.on("request", r => { if (r.url().endsWith("/api/chat/send")) sent.push(JSON.parse(r.postData())); });
  await page.goto(`${BASE}/ide`);
  await page.waitForFunction(() => window.qtlessIDE?.ai && window.qtlessIDE.notebook?.cells.length);
  await page.evaluate(() => window.qtlessIDE.notebook.selectAt(0));
  const P = "#ai-body";
  const count = () => page.evaluate(() => window.qtlessIDE.notebook.cells.length);
  const say = async text => {
    const n = await page.$$eval(`${P} .msg.ai`, m => m.length);
    await page.fill(`${P} #message`, text);
    await page.press(`${P} #message`, "Enter");
    await page.waitForFunction(n => document.querySelectorAll("#ai-body .msg.ai").length > n &&
      !document.querySelector("#ai-body #send").classList.contains("stop"), n);
    return page.$$eval(`${P} .msg.ai`, m => m[m.length - 1].textContent);
  };
  const lastBox = () => page.$$eval(`${P} .proposal`, b => { const x = b[b.length - 1];
    return { status: x.dataset.status, ops: [...x.querySelectorAll(".proposal-ops li")].map(l => l.textContent),
      text: x.querySelector(".proposal-status").textContent, apply: !x.querySelector(".apply").hidden }; });

  // a proposal: shown, nothing changed yet; the model is told it waits
  const first = await say("sweep a rotation");
  check("with Auto-apply off the model is told the proposal waits", sent.at(-1).notebook.auto_apply === false &&
    /Proposed: waiting for the person \(Auto-apply is off\)\./.test(first), first.slice(0, 80));
  const box = await lastBox();
  const ghosts = await page.$$eval("#notebook .nb-ghost", g => g.map(x => x.textContent));
  check("the proposal shows in the pane with its ops and Apply", box.status === "waiting" && box.apply &&
    box.ops.length === 3 && /Insert circuit #rx1/.test(box.ops[0]) && /Then run #sw1/.test(box.ops[2]), JSON.stringify(box));
  check("the notebook shows ghost cells and is unchanged", ghosts.length === 2 && /new sweep cell #sw1/.test(ghosts[1]) &&
    (await count()) === 1, JSON.stringify(ghosts));
  await page.screenshot({ path: `${OUT}/ide-proposal.png` });

  // Reject
  await page.click(`${P} .proposal >> nth=-1 >> .reject`);
  check("Reject leaves the notebook as it was", (await count()) === 1 && (await page.$$("#notebook .nb-ghost")).length === 0 &&
    (await lastBox()).status === "rejected");
  let reply = await say("ok, never mind");
  check("the next message reports the rejection", /rejected/.test(JSON.stringify(sent.at(-1).proposals)) &&
    /Seen: \[Proposal p[0-9a-f]+: rejected\.\]/.test(reply), reply.slice(0, 80));

  // Apply: cells inserted, the sweep runs
  await say("sweep a rotation");
  await page.click(`${P} .proposal >> nth=-1 >> .apply`);
  await page.waitForFunction(() => /Applied; ran 1 cell/.test([...document.querySelectorAll("#ai-body .proposal-status")].at(-1).textContent), null, { timeout: 60000 });
  const swept = await page.evaluate(() => { const nb = window.qtlessIDE.notebook; const c = nb.cells.find(x => x.data.id === "sw1");
    return { n: nb.cells.length, kinds: nb.cells.map(x => x.data.metadata?.qtless?.kind), points: c?.data.metadata.qtless.output?.x?.length }; });
  check("Apply inserts the cells and runs the sweep", swept.n === 3 && swept.kinds.join() === "circuit,circuit,sweep" && swept.points === 5,
    JSON.stringify(swept));
  reply = await say("how did it go?");
  check("the next message reports the applied proposal and its run", /applied; ran #sw1 ok/.test(reply), reply.slice(0, 100));
  check("Undo takes the whole proposal back in one step", await page.evaluate(() => {
    const nb = window.qtlessIDE.notebook; nb.undo(); const n = nb.cells.length; return n === 1; }));

  // an edit: old and new side by side
  await say("edit the circuit");
  const diff = await page.$eval("#notebook .nb-diff", d => ({ old: d.querySelector(".nb-diff-old pre").textContent,
    now: d.querySelector(".nb-diff-new pre").textContent })).catch(() => null);
  check("an edit shows the old and the new text side by side", diff && /cx|h q/.test(diff.old) && /rx\(theta\)/.test(diff.now), JSON.stringify(diff)?.slice(0, 120));
  await page.evaluate(() => { document.documentElement.dataset.theme = "dark"; });
  await page.screenshot({ path: `${OUT}/ide-proposal-diff-dark.png` });
  await page.evaluate(() => window.qtlessTheme.set("midnight"));
  await page.click(`${P} .proposal >> nth=-1 >> .reject`);
  check("rejecting the edit removes the diff", (await page.$$("#notebook .nb-diff")).length === 0);

  // Auto-apply: applies by itself, but not a deletion
  await page.check(`${P} #auto-apply`);
  const autoReply = await say("sweep a rotation");
  check("with Auto-apply on the model is told it applies now", sent.at(-1).notebook.auto_apply === true &&
    /Proposed: applied now \(Auto-apply is on\)\./.test(autoReply), autoReply.slice(0, 80));
  await page.waitForFunction(() => /Applied automatically/.test([...document.querySelectorAll("#ai-body .proposal-status")].at(-1).textContent), null, { timeout: 60000 });
  check("with Auto-apply on a proposal applies itself", (await count()) === 3 && (await lastBox()).status === "auto-applied");
  const delReply = await say("delete the last cell");
  check("and that a deletion still waits", /Proposed: waiting for the person \(it deletes a cell/.test(delReply), delReply.slice(0, 80));
  const del = await lastBox();
  const struck = await page.$$eval("#notebook .nb-proposed-delete", c => c.map(x => x.dataset.id));
  check("a deletion still waits for the person", del.status === "waiting" && /waits for you/.test(del.text) &&
    struck.length === 1 && (await count()) === 3, JSON.stringify({ del, struck }));
  await page.click(`${P} .proposal >> nth=-1 >> .apply`);
  await page.waitForFunction(() => window.qtlessIDE.notebook.cells.length === 2);
  check("Apply then deletes it", !(await page.evaluate(() => window.qtlessIDE.notebook.cells.some(c => c.data.id === "sw1"))));
  const autoKept = await page.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith("qtless.autoApply.")).length);
  check("Auto-apply is kept for this chat", autoKept === 1);

  // reopen the chat: the proposals show what became of them; a new chat starts with Auto-apply off
  await say("thanks");  // reports the deletion
  await page.evaluate(() => window.qtlessIDE.commands.run("ai.newChat"));
  const offInNew = !(await page.isChecked(`${P} #auto-apply`));
  await page.click(`${P} #sidebar-toggle`);
  await page.waitForSelector(`${P} .chat-open`);
  await page.click(`${P} .chat-open`);
  await page.waitForFunction(() => document.querySelectorAll("#ai-body .proposal").length === 5);
  const states = await page.$$eval(`${P} .proposal`, b => b.map(x => x.dataset.status));
  check("a new chat starts with Auto-apply off; the reopened one has it on", offInNew && await page.isChecked(`${P} #auto-apply`));
  check("the reopened chat shows what became of each proposal", states.join() === "rejected,applied,rejected,auto-applied,applied",
    states.join());

  // symbol values on the circuit cell: the run cell gives the value at them (Auto-apply is on here)
  await say("bind theta");
  const bindOp = (await lastBox()).ops[0];
  await page.waitForFunction(() => window.qtlessIDE.notebook.cells.find(c => c.data.id === "run2")?.data.metadata.qtless.output?.value != null,
    null, { timeout: 60000 });
  const bound = await page.evaluate(() => { const nb = window.qtlessIDE.notebook, q = id => nb.cells.find(c => c.data.id === id).data.metadata.qtless;
    return { theta: q("rx2").params.theta, value: q("run2").output.value }; });
  check("a proposal sets a symbol's value and its run cell gives the value there", /with theta=3.14159/.test(bindOp) &&
    bound.theta === 3.14159 && Math.abs(bound.value + 1) < 1e-6, JSON.stringify({ bindOp, bound }));
  const kept = await page.evaluate(() => { const nb = window.qtlessIDE.notebook, c = () => nb.cells.find(x => x.data.id === "rx2");
    const src = c().view.source(); nb.applyOps([{ op: "edit", id: "rx2", params: { theta: 0 } }]);
    return { same: c().view.source() === src, theta: c().data.metadata.qtless.params.theta }; });
  check("an edit of the values alone keeps the circuit's source", kept.same && kept.theta === 0, JSON.stringify(kept));

  check("no console errors", errors.length === 0, errors.slice(0, 3).join(" | "));
  await browser.close();
  const failed = results.filter(r => !r).length;
  console.log(`${results.length - failed}/${results.length} passed`);
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });

// Browser check of attachments against a server whose scripted model echoes its prompt
// (QTLESS_AI_FAKE=echo), so the reply shows what the model got.
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=echo QTLESS_HOME=/tmp/h \
//     .venv/bin/python -m qtless.server --port 8792 &
//   PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/chat_attach_check.js
const { launch, IDE_TIMEOUT, waitServer, watchErrors } = require("./lib.js");
const out = process.env.OUT || ".";
const base = process.env.BASE || "http://127.0.0.1:8792";
const BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n';
const file = (name, text) => ({ name, mimeType: "text/plain", buffer: Buffer.from(text) });

(async () => {
  const browser = await launch();
  const errors = [];
  const r = {};
  const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
  watchErrors(page, errors);
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.setDefaultTimeout(IDE_TIMEOUT);
  await waitServer(base);
  await page.goto(`${base}/`);

  // the paperclip: two files, one wrong type, one removed again
  await page.setInputFiles("#attach-input", [file("bell.qasm", BELL), file("notes.json", '{"a": 1}'), file("run.py", "x")]);
  await page.waitForSelector("#attachments .attach-chip");
  r.rejected = await page.textContent("#turn-status");
  r.chips = await page.$$eval("#attachments .attach-name", (n) => n.map((x) => x.textContent));
  // a drop on the chat adds a third
  await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.items.add(new File(["hello"], "readme.txt", { type: "text/plain" }));
    const zone = document.querySelector(".chat-panel");
    zone.dispatchEvent(new DragEvent("dragover", { dataTransfer: dt, bubbles: true, cancelable: true }));
    zone.dispatchEvent(new DragEvent("drop", { dataTransfer: dt, bubbles: true, cancelable: true }));
  });
  await page.waitForFunction(() => document.querySelectorAll("#attachments .attach-chip").length === 3);
  await page.click('#attachments .attach-remove[aria-label="Remove notes.json"]');
  r.afterRemove = await page.$$eval("#attachments .attach-name", (n) => n.map((x) => x.textContent));
  await page.locator(".composer-box").screenshot({ path: `${out}/attach-composer.png` });

  await page.fill("#message", "what do these hold?");
  await page.press("#message", "Enter");
  await page.waitForSelector(".msg.ai");
  await page.waitForSelector("#send:not(.stop)");
  r.composerCleared = await page.isHidden("#attachments");
  r.bubbleChips = await page.$$eval(".msg.user .attach-name", (n) => n.map((x) => x.textContent));
  const reply = await page.textContent(".msg.ai");
  r.modelGotFile = reply.includes("[Attached file bell.qasm:]") && reply.includes("cx q[0],q[1];") && reply.includes("[Attached file readme.txt:]");
  r.qasmLoadable = await page.$$eval(".msg.ai .code-head span", (n) => n.map((x) => x.textContent));
  await page.locator(".thread").screenshot({ path: `${out}/attach-thread.png` });

  // reopened: the chips come back, and Retry sends the files again from the store
  await page.reload();
  await page.waitForSelector(".msg.user .attach-chip");
  r.reopenedChips = await page.$$eval(".msg.user .attach-name", (n) => n.map((x) => x.textContent));
  await page.hover(".msg.ai");
  await page.click('.msg.ai .turn-action:text("Retry")');
  await page.waitForSelector("#send.stop", { timeout: 2000 }).catch(() => {});
  await page.waitForSelector("#send:not(.stop)");
  await page.waitForSelector(".msg.ai");
  const again = await page.textContent(".msg.ai");
  r.retryKeptFiles = again.includes("[Attached file bell.qasm:]");
  r.retryChips = await page.$$eval(".msg.user .attach-name", (n) => n.map((x) => x.textContent));


  console.log(JSON.stringify(r, null, 1));
  console.log("ERRORS", JSON.stringify(errors));
  await browser.close();
})();

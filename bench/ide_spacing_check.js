// No text sits against a border line: the sub-bar's dropdowns keep a gap before the next label, the
// explorer's empty note and the AI pane's answers keep a margin from the pane edges, an answer has no
// line of its own (the pane's `.ai` rules must not reach `.msg.ai`), also in the narrow layout, and
// across the IDE no text starts within 4px of a visible vertical line.
//   BASE=http://127.0.0.1:8024 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_spacing_check.js
// needs: fake=echo
const { launch, waitServer, waitIDE, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const { check, results } = checker();
const MD = "An answer that wraps over a few lines of the pane.\n\n**Step by step**:\n\n1. `h q[0]` first.\n2. `cx q[0], q[1]` next.\n\n> a quoted note\n\nThe run is saved.";

// text whose first glyph starts less than 4px right of a visible vertical line: an ancestor's left
// border or the left edge of the pane that holds it (buttons and inline code centre their own labels)
const tight = () => {
  const out = [];
  const lineX = e => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (e.matches(".pane")) return r.x + parseFloat(s.borderLeftWidth);
    const w = parseFloat(s.borderLeftWidth);
    return w > 0 && s.borderLeftStyle !== "none" && s.borderLeftColor !== "rgba(0, 0, 0, 0)" ? r.x + w : null;
  };
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode());) {
    const el = n.parentElement;
    if (!n.textContent.trim() || el.closest("button, code, svg, .cm-editor, .katex, [hidden]")) continue;
    if (getComputedStyle(el).visibility === "hidden") continue;
    const rg = document.createRange(); rg.selectNodeContents(n);
    const r = rg.getClientRects()[0];
    if (!r || !r.width) continue;
    for (let a = el, d = 0; a && a !== document.body && d < 12; a = a.parentElement, d++) {
      const x = lineX(a);
      if (x == null) continue;
      if (r.x - x >= 0 && r.x - x < 4) out.push(`"${n.textContent.trim().slice(0, 24)}" ${(r.x - x).toFixed(1)}px from ${a.tagName.toLowerCase()}.${a.className}`);
      break;
    }
  }
  return out;
};
const textX = (page, sel) => page.$eval(sel, e => { const rg = document.createRange(); rg.selectNodeContents(e); return rg.getClientRects()[0].x; });
const paneX = (page, sel) => page.$eval(sel, e => e.getBoundingClientRect().x + parseFloat(getComputedStyle(e).borderLeftWidth));

(async () => {
  await waitServer(BASE);
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = watchErrors(page);
  await page.goto(`${BASE}/ide`);
  await waitIDE(page);
  await page.waitForSelector(".ex-tree > .pane-empty");

  // 1. the sub-bar: each dropdown keeps a gap before the next field's label
  const gaps = await page.$$eval("#toolbar .tb-field", fs => fs.slice(1).map((f, i) => {
    const sel = fs[i].querySelector("select").getBoundingClientRect();
    const rg = document.createRange(); rg.selectNodeContents(f.firstChild);
    return Math.round(rg.getClientRects()[0].x - sel.right);
  }));
  check("a sub-bar dropdown keeps ≥ 12px before the next label", gaps.length === 2 && gaps.every(g => g >= 12), gaps.join(", "));

  // 2. the explorer's empty note keeps a margin from the pane edge
  const note = (await textX(page, ".ex-tree > .pane-empty")) - (await paneX(page, "#explorer"));
  check("the explorer's empty note starts ≥ 8px from the pane edge", note >= 8, `${note.toFixed(1)}px`);

  // 3. an answer in the AI pane: no line of its own, a margin from the pane's edge
  await page.fill(".ai-chat textarea", MD);
  await page.click(".ai-chat .send");
  await page.waitForSelector(".msg.ai p");
  const border = await page.$eval(".msg.ai", e => getComputedStyle(e).borderLeftWidth);
  check("an AI answer draws no left line", border === "0px", border);
  const answer = (await textX(page, ".msg.ai p")) - (await paneX(page, ".pane.ai"));
  check("an AI answer starts ≥ 14px from the pane edge", answer >= 14, `${answer.toFixed(1)}px`);
  const left = await page.evaluate(tight);
  check("no text starts within 4px of a vertical line", !left.length, left.slice(0, 5).join(" | "));
  await page.screenshot({ path: `${OUT}/ide_spacing.png` });

  // 4. narrow: the pane turns into an overlay; its answers stay in the flow
  await page.setViewportSize({ width: 800, height: 800 });
  await page.waitForTimeout(300);
  const pos = await page.$eval(".msg.ai", e => getComputedStyle(e).position);
  check("in the narrow layout an answer is not taken out of the flow", pos !== "absolute", pos);

  check("no page errors", !errors.length, errors.join(" | "));
  await browser.close();
  const failed = results.filter(x => !x).length;
  console.log(failed ? `${failed} FAILED` : `all ${results.length} passed`);
  process.exit(failed ? 1 : 0);
})();

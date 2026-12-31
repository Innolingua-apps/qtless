// A long error text (the [budget] refusal naming a deep ai.toml path) wraps inside the
// IDE's AI pane, with no horizontal overflow.
//   mkdir -p /tmp/h/<deep>/<path>; ai.toml there: [budget] daily = 0, [prices."claude-sonnet-5-5"] input = 3 output = 15
//   QTLESS_AI_CONFIG=<that ai.toml> QTLESS_HOME=/tmp/h python -m qtless.server --port 8031 &
//   BASE=http://127.0.0.1:8031 PLAYWRIGHT_CORE=<path> CHROME=<chromium> node bench/chat_error_wrap_check.js
// needs: toml=budget
const { launch, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8031";
const { check, results } = checker();
(async () => {
  const browser = await launch();
  for (const [label, url, root] of [["IDE AI pane", "/ide", "#ai-body "]]) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    page.setDefaultTimeout(IDE_TIMEOUT);
    await page.goto(BASE + url);
    if (root) await page.waitForFunction(() => window.qtlessIDE?.ai);
    await page.fill(`${root}#message`, "hi");
    await page.press(`${root}#message`, "Enter");
    await page.waitForSelector(`${root}.msg.err`, { timeout: 30000 });
    const r = await page.$eval(`${root}.msg.err`, (n) => {
      const sc = (n.closest("#thread") || n.parentElement);
      return { text: n.textContent, over: n.scrollWidth - n.clientWidth, thread: sc.scrollWidth - sc.clientWidth,
        right: n.getBoundingClientRect().right, parentRight: sc.getBoundingClientRect().right };
    });
    check(`${label}: error mentions the budget`, /\[budget\]/.test(r.text), r.text.slice(0, 60));
    check(`${label}: no horizontal overflow`, r.over <= 0 && r.thread <= 0 && r.right <= r.parentRight + 1, JSON.stringify(r));
    await page.close();
  }
  await browser.close();
  process.exit(results.includes(false) ? 1 : 0);
})();

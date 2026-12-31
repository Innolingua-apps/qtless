// Shared bits of the browser checks (bench/*_check.js): the browser, the page-error watch, the
// ok/FAIL lines and colour contrast. A check runs against a qtless server at BASE and writes its
// screenshots under OUT; bench/run_checks.sh starts a scripted server per check (seeded as the
// check's `// needs:` line asks) and sets both. By hand:
//   BASE=http://127.0.0.1:8000 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/<name>_check.js
// PLAYWRIGHT_CORE names a playwright-core checkout (default: the one `npm install` puts in
// bench/node_modules); CHROME a Chromium binary (default: the one `npx playwright-core install
// chromium` fetched).
const { chromium } = require(process.env.PLAYWRIGHT_CORE || "playwright-core");

const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const launch = (opts = {}) => chromium.launch({ executablePath: process.env.CHROME || undefined, ...opts });

// One shared, generous wait (ms) for a page to come up under load: the IDE's `window.qtlessIDE`, and
// the default timeout of a check's page. waitServer polls /api/info until the server answers.
const IDE_TIMEOUT = 90000;

async function waitServer(base = BASE, timeout = IDE_TIMEOUT) {
  const end = Date.now() + timeout;
  for (;;) {
    try { if ((await fetch(`${base}/api/info`)).ok) return; } catch {}
    if (Date.now() > end) throw new Error(`server at ${base} did not answer /api/info in ${timeout} ms`);
    await new Promise(r => setTimeout(r, 250));
  }
}

const waitIDE = (page) => page.waitForFunction(() => window.qtlessIDE, null, { timeout: IDE_TIMEOUT });

// Collects the page's uncaught errors into `errors` (a fresh array when none is given).
function watchErrors(page, errors = []) {
  page.on("pageerror", e => errors.push(String(e)));
  return errors;
}

// check(name, ok, detail) prints one `ok  `/`FAIL` line and keeps the outcome in `results`, which the
// check's own summary reads at the end (`results.filter(r => !r).length` failed).
function checker() {
  const results = [];
  const check = (name, ok, detail = "") => { results.push(Boolean(ok)); console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? "  " + detail : ""}`); };
  return { check, results };
}

// WCAG relative luminance of an `rgb(r, g, b)` string, and the contrast ratio of two (>= 4.5 reads).
function lum(rgb) {
  const [r, g, b] = rgb.match(/\d+(\.\d+)?/g).slice(0, 3).map(Number).map(v => {
    v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };

module.exports = { chromium, BASE, OUT, launch, IDE_TIMEOUT, waitServer, waitIDE, watchErrors, checker, lum, contrast };

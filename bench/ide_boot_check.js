// Booting the IDE when part of its code fails to download: the browser drops a module graph whose fetch fails
// (a network change aborts every request in flight) and never retries it, which left a blank page. The page
// reloads itself, so a one-off failure still ends in the IDE; when the code keeps failing it stops after a few
// tries and says so, with a Reload button, instead of looping or staying blank.
//   BASE=http://127.0.0.1:8019 PLAYWRIGHT_CORE=<path> CHROME=<chromium> node bench/ide_boot_check.js
const { launch, waitServer, waitIDE, checker } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const { check, results } = checker();

(async () => {
  const browser = await launch();
  await waitServer(BASE);

  // one failed module download: the page reloads and comes up
  {
    const page = await (await browser.newContext()).newPage();
    let aborted = 0, loads = 0;
    page.on("load", () => loads++);
    await page.route("**/ide/icons.js", r => (aborted++ ? r.continue() : r.abort("internetdisconnected")));
    await page.goto(`${BASE}/ide`);
    const up = await waitIDE(page).then(() => true, () => false);
    check("a module that fails to download once: the page reloads into the IDE", up && aborted >= 2 && loads >= 2, `up ${up}, aborted ${aborted}, loads ${loads}`);
    await page.context().close();
  }

  // the code keeps failing: a few tries, then a message and a Reload button, not a loop or a blank page
  {
    const page = await (await browser.newContext()).newPage();
    let aborted = 0;
    await page.route("**/ide/icons.js", r => { aborted++; return r.abort("internetdisconnected"); });
    await page.goto(`${BASE}/ide`);
    const msg = await page.waitForSelector(".boot-failed", { timeout: 20000 }).then(e => e.textContent(), () => null);
    const n = aborted;
    await page.waitForTimeout(3000);
    check("when it keeps failing it stops after a few tries", n >= 2 && n <= 4 && aborted === n, `aborted ${n}, then ${aborted}`);
    check("and says so, with a Reload button", /could not load/i.test(msg || "") && (await page.locator(".boot-failed button").count()) === 1, String(msg));
    await page.unroute("**/ide/icons.js");
    await page.click(".boot-failed button");
    check("Reload then opens the IDE", await waitIDE(page).then(() => true, () => false));
    await page.context().close();
  }

  await browser.close();
  const failed = results.filter(x => !x).length;
  console.log(failed ? `${failed} FAILED` : `all ${results.length} passed`);
  process.exit(failed ? 1 : 0);
})();

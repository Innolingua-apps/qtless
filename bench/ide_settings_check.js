// AI → Settings… edits the default model, effort, caps and providers in ai.toml (keeping a
// backup), shows the providers and their key status, refuses a bad cap; the AI pane's chat
// picker follows the saved default. Run against a server on the scripted provider with its own
// ai.toml (this check writes it):
//   printf '[prices]\n"claude-sonnet-5-5" = {input = 10000, output = 0}\n' > /tmp/ai.toml
//   (first, with the server's QTLESS_AI_CONFIG and QTLESS_AI_VERIFIED: python bench/seed_verified.py, so the AI pane is enabled)
//   QTLESS_AI_FAKE=echo QTLESS_AI_CONFIG=/tmp/ai.toml QTLESS_AI_KEYS=/tmp/ai-keys.json QTLESS_HOME=$(mktemp -d) \
//     python -m qtless.server --port 8015 &
//   BASE=http://127.0.0.1:8015 KEYS=/tmp/ai-keys.json FAKE=echo PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots \
//     node bench/ide_settings_check.js
const fs = require("fs");
const { launch, watchErrors, checker, contrast, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";


const { check, results } = checker();
const DIALOG = ".ide-modal.ide-settings";

(async () => {
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  await page.goto(`${BASE}/ide.html`);
  const providers = async () => (await page.request.get(`${BASE}/api/ai/providers`)).json();
  const path = (await providers()).path;
  const original = fs.readFileSync(path, "utf8");
  const PANE = "#ai-body #model";
  await page.waitForFunction(s => document.querySelector(s)?.options[0]?.textContent.includes("·"), PANE, { timeout: 10000 });
  check("the AI pane's picker shows the default", await page.inputValue(PANE) === "anthropic:claude-sonnet-5-5");

  const openSettings = async () => {
    await page.keyboard.press("Control+Shift+P");
    await page.keyboard.type("ai settings");
    await page.keyboard.press("Enter");
    await page.locator(DIALOG).waitFor({ timeout: 3000 });
  };
  await openSettings();
  const text = await page.textContent(DIALOG);
  check("dialog shows the file, the provider and its key status", text.includes(path) && text.includes("anthropic")
        && /key: found|no key/.test(text), text.slice(0, 200));
  check("dialog shows the prices the file sets", text.includes("claude-sonnet-5-5: input 10000"));
  check("no key value in the page", !/sk-ant-/.test(await page.content()));
  await page.screenshot({ path: `${OUT}/ide_settings.png` });

  // a key typed here is saved to KEYS (the server's QTLESS_AI_KEYS) and never comes back
  const SENT = "sk-ant-bench-SENTINEL-0123456789";
  const ITEM = `${DIALOG} li[data-p="anthropic"]`;
  const keyFile = () => (process.env.KEYS && fs.existsSync(process.env.KEYS) ? fs.readFileSync(process.env.KEYS, "utf8") : "");
  await page.fill(`${ITEM} .set-key input`, SENT);
  await page.click(`${ITEM} .key-save`);
  await page.waitForFunction(s => document.querySelector(s)?.textContent.includes("saved in Settings"), `${ITEM} .key-line`, { timeout: 3000 }).catch(() => {});
  check("Save key saves it and the entry says so", (await page.textContent(`${ITEM} .key-line`)).includes("saved in Settings")
        && keyFile().includes(SENT), await page.textContent(`${ITEM} .key-line`));
  check("the saved key is not in the page", !(await page.content()).includes(SENT)
        && await page.inputValue(`${ITEM} .set-key input`) === "");
  check("the dialog stays open after Save key", (await page.locator(DIALOG).count()) === 1);
  await page.click(`${ITEM} .key-clear`);
  await page.waitForFunction(s => !document.querySelector(s)?.textContent.includes("saved in Settings"), `${ITEM} .key-line`, { timeout: 3000 }).catch(() => {});
  check("Remove saved key removes it", !keyFile().includes(SENT) && (await page.locator(`${ITEM} .key-clear`).count()) === 0);
  // Test, against the scripted provider (QTLESS_AI_FAKE=probe calls the ping tool; any other mode answers in words)
  await page.click(`${ITEM} .key-test`);
  await page.waitForFunction(s => document.querySelector(s)?.textContent, `${ITEM} .test-result`, { timeout: 5000 }).catch(() => {});
  const tested = await page.textContent(`${ITEM} .test-result`);
  check("Test reports the result in the provider's entry", process.env.FAKE === "probe" ? /✓ connected/.test(tested)
        : /no_tools/.test(tested), tested);
  await page.screenshot({ path: `${OUT}/ide_settings_test.png` });
  await page.fill(`${ITEM} .set-key input`, "not a key");
  await page.press(`${ITEM} .set-key input`, "Enter");
  await page.waitForFunction(s => document.querySelector(s)?.textContent, `${ITEM} .key-msg`, { timeout: 3000 }).catch(() => {});
  check("Enter in the key field saves the key, not the form; a bad key shows why",
        /not a key/.test(await page.textContent(`${ITEM} .key-msg`)) && (await page.locator(DIALOG).count()) === 1
        && !keyFile().includes("not a key"), await page.textContent(`${ITEM} .key-msg`));

  // providers: Add from a preset, Fetch models (a dead port says why), rename, remove
  await page.click(`${DIALOG} .p-add`);
  await page.selectOption("#ed-preset", "ollama");
  check("the Ollama preset fills the editor", await page.inputValue("#ed-name") === "ollama"
        && await page.inputValue("#ed-url") === "http://localhost:11434/v1" && await page.isChecked("#ed-nokey"));
  await page.fill("#ed-url", "http://127.0.0.1:9/v1");
  await page.click(`${DIALOG} .ed-fetch`);
  await page.waitForFunction(s => /✗/.test(document.querySelector(s)?.textContent || ""), `${DIALOG} .fetch-result`, { timeout: 8000 }).catch(() => {});
  const fetched = await page.textContent(`${DIALOG} .fetch-result`);
  check("Fetch models on a dead server says it cannot connect", /unreachable/.test(fetched), fetched);
  await page.screenshot({ path: `${OUT}/ide_settings_editor.png` });
  await page.fill("#ed-url", "http://localhost:11434/v1");
  await page.fill("#ed-models", "qwen3-coder:30b");
  await page.click(`${DIALOG} .ed-save`);
  await page.locator(`${DIALOG} li[data-p="ollama"]`).waitFor({ timeout: 3000 }).catch(() => {});
  let file = fs.readFileSync(path, "utf8");
  check("Save provider adds it to the file and the default picker", file.includes('name = "ollama"') && file.includes('key_env = ""')
        && await page.locator('#set-default option[value="ollama:qwen3-coder:30b"]').count() === 1
        && await page.locator(`${DIALOG} .set-editor`).count() === 0, file);
  await page.click(`${DIALOG} li[data-p="ollama"] .p-edit`);
  await page.fill("#ed-name", "local");
  await page.click(`${DIALOG} .ed-save`);
  await page.locator(`${DIALOG} li[data-p="local"]`).waitFor({ timeout: 3000 }).catch(() => {});
  file = fs.readFileSync(path, "utf8");
  check("Edit renames the provider", file.includes('name = "local"') && !file.includes('name = "ollama"')
        && await page.locator(`${DIALOG} li[data-p="ollama"]`).count() === 0, file);
  await page.click(`${DIALOG} li[data-p="local"] .p-remove`);
  await page.click(`${DIALOG} li[data-p="local"] .p-remove`);
  await page.locator(`${DIALOG} li[data-p="local"]`).waitFor({ state: "detached", timeout: 3000 }).catch(() => {});
  check("Remove (clicked twice) drops the provider", !fs.readFileSync(path, "utf8").includes('name = "local"')
        && await page.locator('#set-default option[value^="local:"]').count() === 0);
  await page.screenshot({ path: `${OUT}/ide_settings_providers.png` });

  await page.selectOption("#set-default", "anthropic:claude-opus-5-5");
  await page.selectOption("#set-effort", "high");
  await page.fill("#set-daily", "7");
  await page.click(`${DIALOG} button.primary`);
  await page.locator(DIALOG).waitFor({ state: "detached", timeout: 3000 }).then(() => check("Save closes the dialog", true),
    () => check("Save closes the dialog", false));
  const saved = fs.readFileSync(path, "utf8");
  check("the file has the new settings", saved.includes('default = "anthropic:claude-opus-5-5"') && saved.includes('effort = "high"')
        && saved.includes("daily = 7.0") && saved.includes('"claude-sonnet-5-5" = {input = 10000.0'), saved);
  check("the old file is kept as ai.toml.bak", fs.existsSync(path + ".bak") && fs.readFileSync(path + ".bak", "utf8") === original);
  await openSettings();
  const re = await page.evaluate(() => ["#set-default", "#set-effort", "#set-daily", "#set-monthly"].map(s => document.querySelector(s).value));
  check("reopening shows them", JSON.stringify(re) === JSON.stringify(["anthropic:claude-opus-5-5", "high", "7", ""]), JSON.stringify(re));

  await page.fill("#set-daily", "-1");
  await page.click(`${DIALOG} button.primary`);
  await page.waitForFunction(s => document.querySelector(`${s} .ask-err`)?.textContent, DIALOG, { timeout: 3000 }).catch(() => {});
  const err = await page.textContent(`${DIALOG} .ask-err`);
  check("a bad cap shows the error and saves nothing", /daily cap/.test(err) && fs.readFileSync(path, "utf8") === saved, err);
  for (const theme of ["light", "dark", "midnight"]) {
    await page.evaluate(t => { document.documentElement.dataset.theme = t; }, theme);
    const c = await page.evaluate(() => { const el = document.getElementById("set-daily"); const s = getComputedStyle(el);
      return [s.color, s.backgroundColor]; });
    check(`dialog input contrast ${theme}`, contrast(...c) >= 4.5, contrast(...c).toFixed(2));
  }
  await page.evaluate(() => { document.documentElement.dataset.theme = "light"; });
  await page.keyboard.press("Escape");
  check("Esc closes the dialog", (await page.locator(DIALOG).count()) === 0);

  check("the AI pane's picker follows the saved default", await page.inputValue(PANE) === "anthropic:claude-opus-5-5");
  const after = await providers();
  check("the server reports the saved settings", after.default_model === "claude-opus-5-5" && after.effort === "high"
        && after.budget.daily === 7, JSON.stringify([after.default, after.effort, after.budget]));

  const scroll = await page.evaluate(() => [document.documentElement.scrollWidth <= innerWidth,
                                            document.documentElement.scrollHeight <= innerHeight]);
  check("no page scroll at 1280x800", scroll[0] && scroll[1]);
  const unexpected = errors.filter(e => !/status of 400/.test(e));  // the bad cap's and bad key's refusals are expected
  check("no console errors", unexpected.length === 0 && errors.length <= 2, errors.join(" | "));
  await browser.close();
  const failed = results.filter(x => !x).length;
  console.log(failed ? `${failed} FAILED` : `all ${results.length} passed`);
  process.exit(failed ? 1 : 0);
})();

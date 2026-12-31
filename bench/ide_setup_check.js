// First set-up: with no provider verified the AI pane shows "Set up AI…" instead of the composer;
// the button opens AI → Settings, where each provider reads "not tested"; a passing Test marks it
// "tested ✓" and the pane enables without a reload. Run against a fresh server on the scripted
// provider in its probe mode, with nothing verified (do NOT run bench/seed_verified.py):
//   QTLESS_AI_FAKE=probe QTLESS_AI_CONFIG=/tmp/ai.toml QTLESS_AI_KEYS=/tmp/ai-keys.json \
//     QTLESS_AI_VERIFIED=$(mktemp -u) QTLESS_HOME=$(mktemp -d) python -m qtless.server --port 8016 &
//   BASE=http://127.0.0.1:8016 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_setup_check.js
// needs: fake=probe noverify
const { launch, watchErrors, checker, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";

const { check, results } = checker();
const DIALOG = ".ide-modal.ide-settings";
const ITEM = `${DIALOG} li[data-p="anthropic"]`;

(async () => {
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  await page.goto(`${BASE}/ide.html`);
  const before = await (await page.request.get(`${BASE}/api/ai/providers`)).json();
  check("the server starts with nothing verified", before.ready === false && before.providers.every(p => p.verified === false));
  const prompt = "#ai-body #setup-prompt";
  await page.locator(prompt).waitFor({ timeout: 10000 }).catch(() => {});
  check("the AI pane shows Set up AI… instead of the composer", await page.isVisible(prompt)
        && !(await page.isVisible("#ai-body #message")));
  await page.screenshot({ path: `${OUT}/ide_setup_prompt.png` });

  await page.click(`${prompt} button`);
  await page.locator(DIALOG).waitFor({ timeout: 3000 }).catch(() => {});
  check("Set up AI… opens AI → Settings", (await page.locator(DIALOG).count()) === 1);
  check("the provider reads not tested", /not tested/.test(await page.textContent(`${ITEM} .test-state`).catch(() => "")));

  await page.click(`${ITEM} .key-test`);
  await page.waitForFunction(s => /tested ✓/.test(document.querySelector(s)?.textContent || ""), `${ITEM} .test-state`,
    { timeout: 8000 }).catch(() => {});
  const state = await page.textContent(`${ITEM} .test-state`).catch(() => "");
  check("a passing Test marks the provider tested", /tested ✓/.test(state), state);
  check("the Test result stays in view", /✓ connected/.test(await page.textContent(`${ITEM} .test-result`).catch(() => "")));
  await page.screenshot({ path: `${OUT}/ide_setup_tested.png` });
  await page.keyboard.press("Escape");

  await page.locator("#ai-body #message").waitFor({ timeout: 5000 }).catch(() => {});
  check("the pane enables without a reload", await page.isVisible("#ai-body #message")
        && (await page.locator(prompt).count()) === 0);
  check("the model picker lists the tested provider",
        (await page.$$eval("#ai-body #model option", os => os.map(o => o.value))).some(v => v.startsWith("anthropic:")));

  // Amazon Bedrock: the preset asks for a region and an optional AWS profile instead of a base URL,
  // Fetch models offers Claude's Bedrock ids (Bedrock lists none), and the saved provider passes Test
  await page.evaluate(() => window.dispatchEvent(new Event("qtless:open-ai-settings", { cancelable: true })));
  await page.locator(DIALOG).waitFor({ timeout: 3000 }).catch(() => {});
  await page.click(`${DIALOG} .p-add`);
  await page.selectOption("#ed-preset", "bedrock");
  check("the Bedrock preset shows region and profile, not a base URL",
        await page.isVisible("#ed-region") && await page.isVisible("#ed-profile") && !(await page.isVisible("#ed-url"))
        && (await page.inputValue("#ed-region")) === "us-east-1");
  await page.fill("#ed-models", "");
  await page.click(`${DIALOG} .ed-fetch`);
  await page.waitForFunction(() => document.querySelectorAll(".model-chip").length > 0, null, { timeout: 8000 }).catch(() => {});
  const chips = await page.$$eval(".model-chip", bs => bs.map(b => b.textContent));
  check("Fetch models offers Claude's Bedrock ids", chips.includes("anthropic.claude-sonnet-5-5"), chips.join(","));
  await page.click(".model-chip");
  await page.fill("#ed-region", "eu-west-1");
  await page.click(`${DIALOG} .ed-save`);
  const BR = `${DIALOG} li[data-p="bedrock"]`;
  await page.locator(BR).waitFor({ timeout: 5000 }).catch(() => {});
  const line = await page.textContent(BR).catch(() => "");
  check("the saved Bedrock provider shows its region and how to give it credentials",
        /bedrock · eu-west-1/.test(line) && /key: found|Bedrock API key/.test(line), line.replace(/\s+/g, " ").slice(0, 200));
  const toml = await (await page.request.get(`${BASE}/api/ai/providers`)).json();
  const br = toml.providers.find(p => p.name === "bedrock");
  check("ai.toml has the Bedrock provider", br && br.region === "eu-west-1" && br.models[0] === "anthropic.claude-sonnet-5-5",
        JSON.stringify(br));
  await page.click(`${BR} .key-test`);
  await page.waitForFunction(s => /tested ✓/.test(document.querySelector(s)?.textContent || ""), `${BR} .test-state`,
    { timeout: 8000 }).catch(() => {});
  check("the Bedrock provider passes Test", /tested ✓/.test(await page.textContent(`${BR} .test-state`).catch(() => "")));
  await page.screenshot({ path: `${OUT}/ide_setup_bedrock.png` });
  check("no console errors", errors.length === 0, errors.join(" | "));
  await browser.close();
  const failed = results.filter(x => !x).length;
  console.log(failed ? `${failed} FAILED` : `all ${results.length} passed`);
  process.exit(failed ? 1 : 0);
})();

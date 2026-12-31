// Themes: a first visit is Midnight (gradient chrome, glass popups) whatever the OS prefers; View › Theme and the
// top-bar theme button pick Midnight, Solarized dark or Solarized light, the current one ticked; the choice
// survives a reload, old or blocked storage falls back to Midnight; every text token reads at ≥ 4.5 in each theme
// (on glass over the brightest gradient too); and Solarized dark and light look exactly as recorded before Midnight.
//   BASE=http://127.0.0.1:8012 PLAYWRIGHT_CORE=<path> CHROME=<chromium> OUT=/tmp/shots node bench/ide_theme_check.js
const { launch, waitServer, waitIDE, watchErrors, checker, contrast, IDE_TIMEOUT } = require("./lib.js");
const BASE = process.env.BASE || "http://127.0.0.1:8000";
const OUT = process.env.OUT || "/tmp";


const { check, results } = checker();

const BG = { midnight: "rgb(11, 18, 41)", dark: "rgb(0, 43, 54)", light: "rgb(238, 232, 213)" };  // midnight --bg, base03, base2
const OLD = ["#6d5dfc", "#8b7dff", "#f6f6f9", "#111116", "#7c3aed", "#c4a7ff"];
const TEXT = ["--ink", "--muted", "--accent", "--exact", "--approx", "--error", "--gate-1q", "--gate-2q", "--gate-p",
              "--hl-keyword", "--hl-title", "--hl-string", "--hl-number", "--hl-attr"];
const SURFACES = ["--bg", "--panel", "--accent-soft"];

// each token resolved to rgb() through a probe element
const tokens = page => page.evaluate(names => {
  const probe = document.createElement("span");
  document.body.append(probe);
  const out = {};
  for (const n of names) { probe.style.color = `var(${n})`; out[n] = getComputedStyle(probe).color; }
  const raw = {};
  for (const n of names) raw[n] = getComputedStyle(document.documentElement).getPropertyValue(n).trim().toLowerCase();
  probe.remove();
  return { out, raw };
}, [...TEXT, ...SURFACES, "--accent-ink", "--exact-soft", "--approx-soft", "--error-soft"]);

async function readable(page, theme) {
  const { out, raw } = await tokens(page);
  const low = [];
  for (const f of TEXT) for (const s of SURFACES) {
    const c = contrast(out[f], out[s]);
    if (c < 4.5) low.push(`${f} on ${s} ${c.toFixed(2)}`);
  }
  for (const k of ["exact", "approx", "error"]) {
    const c = contrast(out[`--${k}`], out[`--${k}-soft`]);
    if (c < 4.5) low.push(`--${k} on --${k}-soft ${c.toFixed(2)}`);
  }
  const c = contrast(out["--accent-ink"], out["--accent"]);
  if (c < 4.5) low.push(`--accent-ink on --accent ${c.toFixed(2)}`);
  check(`${theme}: every text token reads at ≥ 4.5`, !low.length, low.join(", "));
  const old = Object.entries(raw).filter(([, v]) => OLD.includes(v)).map(([k, v]) => `${k} ${v}`);
  check(`${theme}: none of the old palette is left`, !old.length, old.join(", "));
}

const theme = page => page.evaluate(() => document.documentElement.dataset.theme);
const bodyBg = page => page.evaluate(() => getComputedStyle(document.body).backgroundColor);

const fs = require("fs"), path = require("path");
const FIXTURE = path.join(__dirname, "fixtures", "solarized-styles.json");
// every surface the theme work touches, and the properties it may touch: Solarized must not move
const SURFACES_STYLE = ["body", ".menubar", ".menu-title.open", ".rail", ".explorer", ".pane.ai", ".center",
  ".statusbar", ".menu-pop", ".menu-pop .menu-item:focus", ".menu-pop .menu-item:focus .mi-keys",
  ".menu-pop .menu-item:focus .mi-icon"];
const PROPS = ["background-color", "background-image", "border-top-color", "border-right-color", "border-radius",
  "box-shadow", "color", "padding-top", "padding-left", "backdrop-filter"];
const styleOf = (page, sels) => page.evaluate(([sels, props]) => {
  const out = {};
  for (const s of sels) {
    const e = document.querySelector(s);
    if (!e) { out[s] = null; continue; }
    const cs = getComputedStyle(e);
    out[s] = Object.fromEntries(props.map(p => [p, cs.getPropertyValue(p)]));
  }
  return out;
}, [sels, PROPS]);

// the shortcuts dialog, then the Edit menu with its first row focused, so every surface exists when measured
async function showSurfaces(page) {
  await page.evaluate(() => window.qtlessIDE.commands.run("help.shortcuts"));
  await page.waitForSelector(".ide-modal");
  const modal = await styleOf(page, [".ide-modal"]);
  await page.keyboard.press("Escape");
  await page.waitForSelector(".ide-modal", { state: "detached" });
  await page.locator("#menus [role=menuitem]", { hasText: /^Edit$/ }).click();
  await page.keyboard.press("ArrowDown");
  const styles = { ...(await styleOf(page, SURFACES_STYLE)), ...modal };
  await page.keyboard.press("Escape");
  return styles;
}

async function sameAsBaseline(page, theme) {
  const now = await showSurfaces(page);
  if (process.env.RECORD) {
    const all = fs.existsSync(FIXTURE) ? JSON.parse(fs.readFileSync(FIXTURE, "utf8")) : {};
    all[theme] = now;
    fs.mkdirSync(path.dirname(FIXTURE), { recursive: true });
    fs.writeFileSync(FIXTURE, JSON.stringify(all, null, 1) + "\n");
    check(`${theme}: baseline recorded`, Object.values(now).every(Boolean), Object.keys(now).filter(k => !now[k]).join(", "));
    return;
  }
  const base = JSON.parse(fs.readFileSync(FIXTURE, "utf8"))[theme];
  const diff = [];
  for (const [s, props] of Object.entries(base)) for (const [p, v] of Object.entries(props || {}))
    if (now[s]?.[p] !== v) diff.push(`${s} ${p}: ${v} → ${now[s]?.[p]}`);
  check(`${theme}: the Solarized look is unchanged`, !diff.length, diff.join(" | "));
}

(async () => {
  const browser = await launch();
  // a light OS preference, no stored choice: still Solarized dark
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: "light" });
  const page = await context.newPage();
  page.setDefaultTimeout(IDE_TIMEOUT);
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  watchErrors(page, errors);
  await waitServer(BASE);
  await page.goto(`${BASE}/ide`);
  await waitIDE(page);

  const BTN = ".menubar-right button.theme-toggle";
  const pick = async (page, id) => {
    await page.locator("#menus [role=menuitem]", { hasText: /^View$/ }).click();
    await page.locator('.menu-pop [data-sub="Theme"]').click();
    await page.locator(`.menu-pop [data-command="view.theme.${id}"]`).click();
  };
  const ticks = page => page.$$eval('.menu-pop [role="menuitemradio"]', rs =>
    rs.map(r => `${r.dataset.command.split(".").pop()}:${r.getAttribute("aria-checked")}`).join(" "));

  check("a first visit is Midnight", (await theme(page)) === "midnight", await theme(page));
  await readable(page, "midnight");
  const corner = await page.evaluate(() => {
    const probe = document.createElement("span"); document.body.append(probe);
    probe.style.color = "var(--chrome)"; const chrome = getComputedStyle(probe).color; probe.remove();
    const b = getComputedStyle(document.querySelector("#split-explorer"), "::after");
    return { chrome, splitter: getComputedStyle(document.querySelector("#split-explorer")).backgroundColor, fill: b.backgroundColor, w: b.width };
  });
  check("midnight: the sheet's rounded corner shows chrome, not the bare gradient; the splitter is chrome too",
    corner.splitter === corner.chrome && corner.fill === corner.chrome && corner.w === "10px", JSON.stringify(corner));
  const sheet = await page.locator(".center").boundingBox();  // the work sheet's rounded corner, close up
  await page.screenshot({ path: `${OUT}/ide-theme-midnight-corner.png`, clip: { x: sheet.x - 30, y: sheet.y - 20, width: 120, height: 70 } });
  const look = await page.evaluate(() => {
    const cs = e => getComputedStyle(document.querySelector(e));
    return { backdrop: cs("body").backgroundImage, bar: cs(".menubar").backgroundColor, center: cs(".center").backgroundColor };
  });
  check("midnight: a gradient behind tinted chrome, a solid work sheet",
    /gradient/.test(look.backdrop) && /rgba\(.+, 0\.\d+\)/.test(look.bar) && /^rgb\(/.test(look.center), JSON.stringify(look));
  await page.locator("#menus [role=menuitem]", { hasText: /^Edit$/ }).click();
  await page.keyboard.press("ArrowDown");
  const glass = await page.evaluate(() => {
    const pop = getComputedStyle(document.querySelector(".menu-pop"));
    const row = document.querySelector(".menu-pop .menu-item:focus"), rs = getComputedStyle(row);
    const probe = document.createElement("span"); document.body.append(probe);
    const tok = n => { probe.style.color = `var(${n})`; return getComputedStyle(probe).color; };
    const out = { blur: pop.backdropFilter, rowBg: rs.backgroundColor, hl: tok("--row-hl"), ink: tok("--row-hl-ink"),
      keys: getComputedStyle(row.querySelector(".mi-keys")).color, icon: getComputedStyle(row.querySelector(".mi-icon")).color,
      radius: pop.borderRadius };
    probe.remove();
    return out;
  });
  check("midnight: menus are frosted glass, rounded", /blur/.test(glass.blur) && glass.radius === "10px", JSON.stringify(glass));
  check("midnight: the active row is the solid blue highlight", glass.rowBg === glass.hl, JSON.stringify(glass));
  check("midnight: the active row's keys and icon are white like its text", glass.keys === glass.ink && glass.icon === glass.ink, JSON.stringify(glass));
  const dis = await page.evaluate(() => {
    const row = document.querySelector('.menu-pop .menu-item[aria-disabled="true"]');
    if (!row) return null;
    row.focus();
    const c = s => { const e = row.querySelector(s); return e ? getComputedStyle(e).color : null; };
    return { row: getComputedStyle(row).color, keys: c(".mi-keys"), arrow: c(".mi-arrow") };
  });
  check("midnight: a focused disabled row is dimmed as a whole, keys and arrow too",
    !!dis && (dis.keys || dis.arrow) && [dis.keys, dis.arrow].filter(Boolean).every(x => x === dis.row), JSON.stringify(dis));
  await page.keyboard.press("ArrowUp");
  const pill = await page.evaluate(() => {
    const probe = document.createElement("span"); document.body.append(probe);
    probe.style.color = "var(--bar-open)"; const tok = getComputedStyle(probe).color; probe.remove();
    return { open: getComputedStyle(document.querySelector(".menu-title.open")).backgroundColor, tok };
  });
  check("midnight: the open menu title sits in a translucent pill", pill.open === pill.tok && /rgba\(255, 255, 255, 0\.\d+\)/.test(pill.open), JSON.stringify(pill));
  await page.screenshot({ path: `${OUT}/ide-theme-midnight.png` });
  await page.screenshot({ path: `${OUT}/ide-theme-midnight-menu.png`, clip: { x: 0, y: 0, width: 420, height: 280 } });
  await page.keyboard.press("Escape");

  // text on glass and on tinted chrome, composited over the gradient's brightest stop (the top-left glow)
  const onGlow = await page.evaluate(() => {
    const probe = document.createElement("span"); document.body.append(probe);
    const rgba = n => { probe.style.color = `var(${n})`; return getComputedStyle(probe).color.match(/[\d.]+/g).map(Number); };
    const over = (top, base) => { const a = top[3] ?? 1; return `rgb(${[0, 1, 2].map(i => Math.round(top[i] * a + base[i] * (1 - a))).join(", ")})`; };
    const GLOW = [0x4a, 0x68, 0xb8];
    const out = {};
    for (const s of ["--pop-bg", "--chrome", "--chrome-rail"]) out[s] = over(rgba(s), GLOW);
    probe.style.color = "var(--ink)"; out.ink = getComputedStyle(probe).color;
    probe.style.color = "var(--muted)"; out.muted = getComputedStyle(probe).color;
    probe.remove();
    return out;
  });
  const lowGlow = [];
  for (const s of ["--pop-bg", "--chrome", "--chrome-rail"]) for (const f of ["ink", "muted"]) {
    const c = contrast(onGlow[f], onGlow[s]);
    if (c < 4.5) lowGlow.push(`${f} on ${s} over the glow ${c.toFixed(2)}`);
  }
  check("midnight: text on glass and chrome reads at ≥ 4.5 over the brightest gradient", !lowGlow.length, lowGlow.join(", "));

  // the palette's selected row is the blue highlight: its match letters, icon and keys read on it too
  await page.evaluate(() => window.qtlessIDE.commands.run("view.palette"));
  await page.keyboard.type("un");
  const pal = await page.evaluate(() => {
    const row = document.querySelector('.pal-item[aria-selected="true"]'), bg = getComputedStyle(row).backgroundColor;
    const col = s => { const e = row.querySelector(s); return e ? getComputedStyle(e).color : null; };
    return { bg, label: getComputedStyle(row).color, b: col(".pal-label b"), icon: col(".pal-icon"), keys: col(".pal-keys"), why: col(".pal-why"),
      radius: getComputedStyle(row).borderTopLeftRadius };
  });
  const palLow = Object.entries(pal).filter(([k, c]) => k !== "bg" && c && contrast(c, pal.bg) < 4.5).map(([k, c]) => `${k} ${contrast(c, pal.bg).toFixed(2)}`);
  check("midnight: the palette's selected row reads at ≥ 4.5 throughout", !!pal.b && !palLow.length, `${palLow.join(", ")} ${JSON.stringify(pal)}`);
  check("midnight: palette rows are rounded like menu rows", pal.radius === "7px", pal.radius);
  await page.keyboard.press("Escape");
  // the palette marks the current theme the way the menu does
  await page.evaluate(() => window.qtlessIDE.commands.run("view.palette"));
  await page.keyboard.type("theme");
  const palTicks = await page.evaluate(async () => {
    const { icon } = await import("/ide/icons.js");
    const t = document.createElement("template"); t.innerHTML = icon("check"); const ref = t.content.firstElementChild.innerHTML;
    return [...document.querySelectorAll('.pal-item[data-command^="view.theme."]')]
      .map(r => `${r.dataset.command.slice(11)}:${r.querySelector(".pal-icon svg").innerHTML === ref}`).sort().join(" ");
  });
  check("the palette ticks the current theme", palTicks === "dark:false light:false midnight:true", palTicks);
  await page.keyboard.press("Escape");

  // a narrow window lays the explorer over the notebook: there it is solid, not see-through chrome
  await page.setViewportSize({ width: 1000, height: 800 });
  await page.evaluate(() => document.querySelector(".main").classList.add("narrow-explorer-open"));
  const overlay = await page.evaluate(() => getComputedStyle(document.querySelector(".explorer")).backgroundColor);
  check("midnight: the narrow explorer overlay is opaque", /^rgb\(/.test(overlay), overlay);
  await page.evaluate(() => document.querySelector(".main").classList.remove("narrow-explorer-open"));
  await page.setViewportSize({ width: 1280, height: 800 });

  const btn = page.locator(BTN);
  check("the top bar has the theme button", (await btn.count()) === 1);
  check("it is named Theme", (await btn.getAttribute("aria-label")) === "Theme" && (await btn.getAttribute("title")) === "Theme");
  const bb = await btn.boundingBox(), dev = await page.locator("#device").boundingBox();
  check("it is small and sits before the device pill", bb && bb.width <= 28 && bb.height <= 28 && bb.x < dev.x, JSON.stringify(bb));

  // the button opens the three themes, the current one ticked
  check("closed, the button says so", (await btn.getAttribute("aria-expanded")) === "false");
  await btn.click();
  check("the button lists the three themes, Midnight ticked", (await ticks(page)) === "midnight:true dark:false light:false", await ticks(page));
  check("open, the button says so", (await btn.getAttribute("aria-expanded")) === "true");
  await page.keyboard.press("ArrowDown");
  check("ArrowDown on the mouse-opened button moves into the list",
    (await page.evaluate(() => document.activeElement?.dataset.command)) === "view.theme.midnight");
  await page.keyboard.press("Escape");
  check("closed again, the button says so", (await btn.getAttribute("aria-expanded")) === "false");
  check("Escape closes it and returns focus to the button",
    (await page.locator(".menu-pop").count()) === 0 && await page.evaluate(s => document.activeElement === document.querySelector(s), BTN));
  // keyboard: Enter opens with the first row focused; ArrowDown, Enter picks Solarized dark
  await btn.focus();
  await page.keyboard.press("Enter");
  const first = await page.evaluate(() => document.activeElement?.dataset.command);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  check("the keyboard opens it on the first row and picks a theme", first === "view.theme.midnight" && (await theme(page)) === "dark", `${first} ${await theme(page)}`);
  check("dark has the Solarized dark background", (await bodyBg(page)) === BG.dark, await bodyBg(page));
  await readable(page, "dark");
  await sameAsBaseline(page, "dark");
  check("solarized: the work sheet stays square", (await page.evaluate(() => getComputedStyle(document.querySelector(".center")).borderTopLeftRadius)) === "0px");
  check("solarized: the splitter stays the background, no corner fill", (await page.evaluate(() => [getComputedStyle(document.querySelector("#split-explorer")).backgroundColor === getComputedStyle(document.querySelector(".center")).backgroundColor, getComputedStyle(document.querySelector("#split-explorer"), "::after").width].join())) === "true,0px");
  await page.evaluate(() => window.qtlessIDE.commands.run("view.palette"));
  check("solarized: palette rows stay square", (await page.evaluate(() => getComputedStyle(document.querySelector(".pal-item")).borderTopLeftRadius)) === "0px");
  await page.keyboard.press("Escape");
  await page.screenshot({ path: `${OUT}/ide-theme-dark.png` });

  // View › Theme ▸ Solarized light
  await pick(page, "light");
  check("View › Theme picks Solarized light", (await theme(page)) === "light" && (await bodyBg(page)) === BG.light);
  check("the choice is stored", (await page.evaluate(() => localStorage.getItem("qtless.theme"))) === "light");
  await readable(page, "light");
  await sameAsBaseline(page, "light");
  check("solarized: the work sheet stays square", (await page.evaluate(() => getComputedStyle(document.querySelector(".center")).borderTopLeftRadius)) === "0px");
  check("solarized: the splitter stays the background, no corner fill", (await page.evaluate(() => [getComputedStyle(document.querySelector("#split-explorer")).backgroundColor === getComputedStyle(document.querySelector(".center")).backgroundColor, getComputedStyle(document.querySelector("#split-explorer"), "::after").width].join())) === "true,0px");
  await page.screenshot({ path: `${OUT}/ide-theme-light.png` });
  await page.reload();
  await waitIDE(page);
  check("light survives a reload", (await theme(page)) === "light" && (await bodyBg(page)) === BG.light);
  await page.locator("#menus [role=menuitem]", { hasText: /^View$/ }).click();
  await page.locator('.menu-pop [data-sub="Theme"]').click();
  check("the submenu ticks the current theme", (await ticks(page)) === "midnight:false dark:false light:true", await ticks(page));
  await page.keyboard.press("Escape"); await page.keyboard.press("Escape");

  await pick(page, "midnight");
  check("Midnight can be picked back", (await theme(page)) === "midnight");
  await page.reload();
  await waitIDE(page);
  check("midnight survives a reload", (await theme(page)) === "midnight" && (await page.evaluate(() => getComputedStyle(document.querySelector(".center")).backgroundColor)) === BG.midnight);

  // stored values from older builds, and storage that throws
  for (const old of ["system", "", "solarized"]) {
    await page.evaluate(v => localStorage.setItem("qtless.theme", v), old);
    await page.reload();
    await waitIDE(page);
    check(`an old '${old}' choice opens midnight`, (await theme(page)) === "midnight", await theme(page));
  }
  const blocked = await context.newPage();
  blocked.setDefaultTimeout(IDE_TIMEOUT);
  await blocked.addInitScript(() => {
    Object.defineProperty(window, "localStorage", { get() { throw new Error("blocked"); } });
  });
  await blocked.goto(`${BASE}/ide`);
  await waitIDE(blocked);
  const b0 = await blocked.evaluate(() => document.documentElement.dataset.theme);
  await blocked.evaluate(() => window.qtlessIDE.commands.run("view.theme.light"));
  const b1 = await blocked.evaluate(() => document.documentElement.dataset.theme);
  check("blocked storage: opens midnight, and the picker still works", b0 === "midnight" && b1 === "light", `${b0} ${b1}`);
  await blocked.close();

  check("no console errors", !errors.length, errors.join(" | "));
  await browser.close();
  const failed = results.filter(x => !x).length;
  console.log(failed ? `${failed} FAILED` : `all ${results.length} passed`);
  process.exit(failed ? 1 : 0);
})();

// The Outline section of the explorer: the headings (# to ######) of the active notebook's
// markdown cells, indented by level. A click selects the heading's cell and scrolls to it.
// The current heading is the one clicked (while its cell stays selected), else the selected
// cell's first heading, else the last heading above the selected cell. A collapsed section's
// heading (notebook.js) is marked.
import { el, elc } from "../shared/dom.js";
import { kindOf } from "./notebook.js";
import { parseHeadings } from "./headings.js";

// [{level, text, index, n, collapsed}] over the notebook's markdown cells, in document order
export function headings(nb) {
  const out = [];
  nb.cells.forEach((c, index) => {
    if (kindOf(c.data) !== "markdown") return;
    parseHeadings(c.view.source()).forEach((h, k) => out.push({ ...h, index, n: out.length, collapsed: k === 0 && !!c.data.metadata.qtless?.collapsed }));
  });
  return out;
}

export function createOutline({ ide, el: host }) {
  let picked = null;  // "index:n" of the heading clicked last
  let last = "";      // what is shown, to skip a re-render that changes nothing

  function current(hs, sel) {
    if (picked && Number(picked.split(":")[0]) !== sel) picked = null;
    const own = hs.filter(h => h.index === sel);
    return (picked && own.find(h => `${h.index}:${h.n}` === picked)) || own[0] || hs.filter(h => h.index < sel).at(-1) || null;
  }

  function render() {
    const nb = ide.notebook, hs = nb?.cells ? headings(nb) : [], sel = nb?.sel ?? -1;
    const cur = current(hs, sel);
    const sig = JSON.stringify([hs, cur?.n ?? -1]);
    if (sig === last) return;
    last = sig;
    host.replaceChildren();
    if (!nb) { host.append(elc("p", "pane-empty", "No notebook open.")); return; }
    if (!hs.length) { host.append(elc("p", "pane-empty", "No headings yet: a markdown cell starting with # adds one.")); return; }
    for (const h of hs) {
      const row = el("div", { class: `ex-row toc-row${h === cur ? " current" : ""}${h.collapsed ? " collapsed" : ""}`, role: "treeitem", tabindex: "0",
        "aria-level": h.level, "data-level": h.level, "data-index": h.index, title: `cell [${h.index + 1}]` });
      row.style.setProperty("--depth", h.level - 1);
      if (h === cur) row.setAttribute("aria-current", "true");
      row.append(elc("span", "ex-name", h.text || "(untitled heading)"));
      const go = () => { picked = `${h.index}:${h.n}`; nb.selectAt(h.index); render(); };
      row.addEventListener("click", go);
      row.addEventListener("keydown", e => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); }
        else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); (e.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling)?.focus(); }
      });
      host.append(row);
    }
    host.querySelector(".toc-row.current")?.scrollIntoView({ block: "nearest" });
  }

  ide.commands.onChange(render);
  render();
  return { refresh: render, focus: () => (host.querySelector(".toc-row.current") || host.querySelector(".toc-row") || host).focus() };
}

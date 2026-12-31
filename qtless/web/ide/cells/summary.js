// Cells qtless does not run (code cells from Jupyter, plain raw cells) are kept and shown read-only.
export function summaryView(data, el) {
  el.classList.add("summary-cell");
  const line = document.createElement("div");
  line.className = "sum-line mono";
  line.textContent = data.source || "(empty)";
  const note = document.createElement("div");
  note.className = "sum-note";
  note.textContent = `${data.cell_type} cell, kept as is; qtless does not run it`;
  el.append(line, note);
  return {
    source: () => data.source,
    focus: () => {},
    blur: () => {},
    destroy: () => {},
  };
}

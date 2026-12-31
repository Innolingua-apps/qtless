// Markdown headings, as the outline and the notebook's sections see them: `#` to `######` at
// the start of a line, fenced code skipped, the text without code ticks, emphasis or link targets.
export const HEADING = /^ {0,3}(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$/;
export const FENCE = /^\s*(```|~~~)/;
const plain = s => s.replace(/`([^`]*)`/g, "$1").replace(/\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/\*\*|__/g, "");

// [{level, text}] in order
export function parseHeadings(text) {
  const out = [];
  let fenced = false;
  for (const line of String(text ?? "").split("\n")) {
    if (FENCE.test(line)) { fenced = !fenced; continue; }
    const m = !fenced && HEADING.exec(line);
    if (m) out.push({ level: m[1].length, text: plain(m[2]) });
  }
  return out;
}

// Small DOM and number helpers shared by the pages. ES module.
export const $ = (id) => document.getElementById(id);
export const SVGNS = "http://www.w3.org/2000/svg";

// el(tag, attrs, text): attrs is an object of attributes.
export function el(tag, attrs = {}, text) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
}
// elc(tag, cls, text): the same with a class name instead of attributes.
export function elc(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
export function svg(tag, attrs = {}, text) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
}
// fmt: a number to `digits` significant digits (exponent form when tiny or huge).
export function fmt(x, digits = 6) {
  if (x === null || x === undefined) return "–";
  if (x === 0) return "0";
  const a = Math.abs(x);
  if (a >= 1e-3 && a < 1e5) return Number(x.toPrecision(digits)).toString();
  return x.toExponential(2);
}
// fmtNum: the chat's plainer form (integers as they are, else 6 significant digits).
export const fmtNum = (x) => (typeof x === "number" ? (Number.isInteger(x) ? String(x) : x.toPrecision(6)) : String(x));
// esc: HTML-escape text for innerHTML (also the quote characters, for attribute values).
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
// copyText: to the clipboard; on plain http (no secure context) through a hidden textarea.
export async function copyText(s) {
  try {
    await navigator.clipboard.writeText(s);
  } catch {
    const t = document.createElement("textarea");
    t.value = s;
    t.style.cssText = "position:fixed;opacity:0";
    document.body.append(t);
    t.select();
    document.execCommand("copy");
    t.remove();
  }
}

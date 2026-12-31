// JSON the way Python's json.dumps(indent=1, sort_keys=True, ensure_ascii=False) writes it, so a
// notebook saved by the IDE and one saved by qtless.notebook are the same bytes. Numbers follow
// repr(float): exponent form below 1e-4 and from 1e16, with a sign and at least two exponent
// digits ("2.98e-08", "1e+16"). JSON cannot tell 1.0 from 1, so integral values stay plain.
export function num(v) {
  if (!Number.isFinite(v)) return "null";
  const a = Math.abs(v);
  if (a === 0 || (Number.isInteger(v) && a < 1e16) || (a >= 1e-4 && a < 1e16)) return JSON.stringify(v);
  const [mant, exp] = v.toExponential().split("e");  // the shortest digits that read back exactly
  const e = Number(exp);
  return `${mant}e${e < 0 ? "-" : "+"}${String(Math.abs(e)).padStart(2, "0")}`;
}

export function stringify(v, ind = "") {
  if (Array.isArray(v)) {
    if (!v.length) return "[]";
    const inner = ind + " ";
    return `[\n${v.map(x => inner + stringify(x, inner)).join(",\n")}\n${ind}]`;
  }
  if (v && typeof v === "object") {
    const keys = Object.keys(v).filter(k => v[k] !== undefined).sort();
    if (!keys.length) return "{}";
    const inner = ind + " ";
    return `{\n${keys.map(k => `${inner}${JSON.stringify(k)}: ${stringify(v[k], inner)}`).join(",\n")}\n${ind}}`;
  }
  if (typeof v === "number") return num(v);
  return JSON.stringify(v ?? null);
}

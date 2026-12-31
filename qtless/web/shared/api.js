// JSON client for the qtless server: GET when body is undefined, POST otherwise.
// Errors carry the server's message, `line` when it names a source line, the HTTP `status` and
// the whole reply as `data` (a stopped run answers 409 {stopped, run_id}).
export async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  let data;
  try { data = await r.json(); } catch { data = { error: `HTTP ${r.status}` }; }
  if (!r.ok) { const e = new Error(data.error || `HTTP ${r.status}`); Object.assign(e, { line: data.line, status: r.status, data }); throw e; }
  return data;
}

// The OpenQASM text of a tool call's circuit: a string as it is, else the server renders the JSON circuit.
export const circuitQasm = (circuit) => (typeof circuit === "string" ? Promise.resolve(circuit)
  : api("/api/chat/qasm", { circuit }).then((r) => r.qasm));

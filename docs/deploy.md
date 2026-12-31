# Running the web app

```
python -m qtless.server                      # http://127.0.0.1:8000
python -m qtless.server --host 0.0.0.0       # reach it from your laptop over the LAN
python -m qtless.server --device gb10        # budget plans for a GB10 even when testing elsewhere
python -m qtless.server --workspace ~/nb     # where the IDE opens and saves files (default ~/qtless-workspace)
```

`/` is the IDE: notebooks of circuit, run, sweep and markdown cells in tabs, an explorer
(files, projects, runs, examples), menus with a command palette (Ctrl/⌘+Shift+P) and the AI
pane.

The IDE's files stay inside the workspace folder: `.ipynb .qasm .json .md .txt` up to 5 MB,
deleted ones go to its `.trash/`. Like the chat, the file API answers only this machine and
your tailnet.

In the code, `qtless/server.py` is the HTTP plumbing (the request handler, `main`, the route
table) over `qtless/web_routes/`, one module per concern (`sim`, `chat`, `ai`, `runs`,
`workspace`, `search`); each route says who may call it (`private`, `json_only`), and
`qtless/httpsec.py` holds the two rules behind that: the Host check against DNS rebinding and
the chat's network rule.

No web framework needed: the server is standard-library Python and the UI is
plain HTML/JS in `qtless/web`. It gives you, as cells of a notebook:

* An OpenQASM 2 editor (paste circuits from Qiskit, Cirq and others) with
  line-level error messages, plus examples with size knobs (Explorer → Examples).
* A live circuit diagram; pick a gate in the palette and click wires to add it.
* A live **plan**: as you edit, Qtless shows which method it will use, whether
  it is exact, the memory it needs against your card, and what it ruled out.
* Results with error bars, sample histograms and amplitudes for small circuits.
* Sliders for symbolic parameters (`rzz(2*gamma) q[0],q[1];`) that re-run as
  you drag, and a parameter sweep that runs all points in one batched pass.

`--host 0.0.0.0` exposes the server to your network with no authentication;
use it only on a network you trust. Anyone on it can plan, run and sweep, but recording a run
(`record` or `project`) is refused (403) like reading stored runs: only this machine and your
tailnet write the store.

## Over a tailnet

The simplest way is to listen on this machine's tailnet address,
`--host 100.x.y.z` (from `tailscale ip -4`): the app is then at `http://100.x.y.z:8000/` for
your tailnet's devices, and the chat answers tailnet peers (both ends in `100.64.0.0/10` or
`fd7a:115c:a1e0::/48`, no proxy headers). Every tailnet device gets the chat this way;
`QTLESS_TAILNET_USERS` needs the next option. Alternatively keep the server on `127.0.0.1` and
let Tailscale put HTTPS in front of it: `tailscale serve --bg 8000` (needs Serve enabled for the tailnet, once, in the admin
console). The app is then at `https://<machine>.<tailnet>.ts.net/` for your tailnet's
devices. The chat routes accept a request proxied by `tailscale serve` only when it carries a
tailnet identity (`Tailscale-User-Login`); set `QTLESS_TAILNET_USERS=a@x,b@y` to allow only
those logins. Funnel (public internet) requests are refused, and so is any other proxy
without a tailnet identity. To keep the server running without a login, a user systemd unit
works: `ExecStart=<qtless>/.venv/bin/python -m qtless.server --host <address> --port 8000`,
`Restart=on-failure` and `RestartSec=5` (it retries until the tailnet address is up),
with the API key saved in AI → Settings… or in its environment (`Environment=` or `EnvironmentFile=`), plus `loginctl enable-linger`.

The server answers only requests addressed to one of its own names, so a web page cannot reach
it by pointing its own hostname at this machine (DNS rebinding): an IP address, `localhost`,
a MagicDNS name (`*.ts.net`), this machine's hostname (and `<hostname>.local`). To reach it
under another name (a reverse proxy, an `/etc/hosts` alias), list that name in
`QTLESS_ALLOWED_HOSTS=qtless.lab.example,other.example`.

## Containers

Without a GPU, `Dockerfile.cpu` builds the same app on `python:3.12-slim`:
`docker compose up -d qtless-cpu` serves it on 127.0.0.1:8000. The rest of this section is the GPU image.

### GPU image (CUDA 13)

The `Dockerfile` builds the environment from `uv.lock` on `nvidia/cuda:13.0.2-runtime-ubuntu24.04`
(plus the CUDA header packages, which CuPy needs to compile its kernels), runs as a non-root
user, and keeps the experiment store in the `/data` volume. It needs the NVIDIA container
toolkit on the host.

```bash
docker build -t qtless --build-arg GIT_COMMIT=$(git rev-parse HEAD) \
  --build-arg GIT_DIRTY=$(git status --porcelain --untracked-files=no | grep -q . && echo 1 || echo 0) .
docker run --rm --gpus all qtless qtless-doctor
docker run --rm --gpus all qtless python -m pytest -q tests
docker run -d --gpus all -p 127.0.0.1:8000:8000 -v qtless-data:/data qtless
```

`compose.yaml` runs the same image with `mem_limit: 20g` (`docker compose up -d`). The planner
reads the limit from the cgroup: under 20 GB it budgets 19.8 GB, 31 qubits at complex64 (the
host reserve, `QTLESS_RESERVE_GB`, is not taken from a container's limit). On the GB10 the
GPU's allocations are not charged to the container's memory, so the limit holds only because
qtless plans within it.

There is no checkout inside the image, so runs record the commit from `GIT_COMMIT` and
`GIT_DIRTY` (`QTLESS_GIT_COMMIT` / `QTLESS_GIT_DIRTY`). The image leaves out qiskit (the
`oracle` extra): the oracle tests skip. The chat needs `ANTHROPIC_API_KEY` passed to the container, and it refuses clients
that reach it through Docker's network.

## Environment variables

None is needed; each changes one default.

| Variable | What it sets | Default |
|---|---|---|
| `QTLESS_HOME` | The experiment store (SQLite, stored arrays), the GPU lock and the MCP token | `~/.qtless` |
| `QTLESS_WORKSPACE` | The folder the IDE opens and saves files in (`--workspace` wins) | `~/qtless-workspace` |
| `QTLESS_DEVICE` | What `device="auto"` means: `cpu`, `gpu` or a profile such as `rtx4090` ([hardware.md](hardware.md)) | GPU if CuPy works, else CPU |
| `QTLESS_RESERVE_GB` | Memory left for other processes when the budget comes from system memory | `8`, or half of what is available if that is less |
| `QTLESS_RETENTION_DAYS` | Stored arrays older than this are deleted when the server starts; run rows always stay | keep forever |
| `QTLESS_GPU_LOCK` | The lock file that queues jobs across qtless-server and qtless-mcp | `$QTLESS_HOME/gpu.lock` |
| `QTLESS_CIRCUIT_ROOT` | Where MCP tools read circuits given as `{"path": ...}` | the server's working directory |
| `QTLESS_MCP_TOKEN` | The bearer token of `qtless-mcp --http` ([mcp.md](mcp.md)) | `$QTLESS_HOME/mcp-token`, created on first start |
| `QTLESS_ALLOWED_HOSTS` | Extra host names the server answers (comma separated), against DNS rebinding | IP addresses, `localhost`, `*.ts.net`, this hostname |
| `QTLESS_TAILNET_USERS` | Tailnet logins allowed to use the chat through `tailscale serve` (comma separated) | every login on the tailnet |
| `QTLESS_AI_CONFIG` | The AI settings file ([ai.md](ai.md)) | `~/.config/qtless/ai.toml` |
| `QTLESS_AI_KEYS` | The file of keys saved in AI → Settings… | `~/.config/qtless/ai-keys.json` |
| `QTLESS_AI_VERIFIED` | The record of providers that passed Test (hashes, never keys) | `~/.config/qtless/ai-verified.json` |
| `QTLESS_AI_FAKE` | A scripted model instead of a provider, such as `echo` or `ghz`; an unknown mode lists them (tests and browser checks) | unset: a real provider |
| `QTLESS_GIT_COMMIT` | The commit runs record where there is no checkout (the container sets it from its build argument) | read from git |
| `QTLESS_GIT_DIRTY` | `1` when that commit had uncommitted changes, `0` when not | read from git |

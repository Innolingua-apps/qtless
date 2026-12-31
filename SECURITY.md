# Security

## Reporting a vulnerability

Please report it privately: open this repository's **Security** tab and choose
**Report a vulnerability**. Only the maintainers can read the report. Please do not open a public
issue for it. Say what an attacker can do, on which version or commit, and how to reproduce it. The
maintainers agree on a disclosure date with you once a fix is ready.

## Supported versions

Fixes go into the latest release, 0.1.x for now.

## What the server exposes

qtless is built to run on your own machine, and the web app has **no login**.

- `qtless-server` listens on `127.0.0.1` by default, so only this machine can reach it.
- `--host 0.0.0.0` (or any other address) opens it to the network. Anyone who can reach it can
  plan, run, sweep and cancel circuits, which uses your CPU or GPU. Use it only on a network you trust.
- Even then, the chat, the AI settings and keys, the IDE's files, and writing or reading the
  experiment store answer only this machine and your tailnet. A request through any other
  proxy, Tailscale Funnel included, is refused.
- The server answers only requests addressed to one of its own names, so a web page cannot
  reach it through DNS rebinding. `QTLESS_ALLOWED_HOSTS` adds names.
- `qtless-mcp --http` requires a bearer token on every request. The token file in
  `~/.qtless` is created readable only by you, and a token file that others can read is refused.
- API keys saved in the app are kept in `~/.config/qtless/ai-keys.json`, readable only by you.
  They are never written to `ai.toml`, never logged, and never sent to the browser.

Bugs in these rules are vulnerabilities; please report them as above.
[docs/deploy.md](docs/deploy.md) has the details of each rule.

# AI: the chat, providers and spend

The IDE's AI pane runs conversations with a model over the qtless tools. It needs the `ai` and
`mcp` extras and a provider that passed **Test** (below). Run the server on this machine or your
tailnet ([deploy.md](deploy.md)): the chat answers nobody else.

## The chat

The chat is the IDE's AI pane (AI → Ask, or ✦ on a cell): just start typing, or pick one of the
starter prompts. The first message creates the chat, titled after it, in a new project named
after the title (or in the project named under the starters). Replies stream word by word;
the round button sends, and stops the turn while one runs. Chats are saved in the store and
reopen after a restart: the chat's title opens the saved chats by date (Today, Yesterday,
Previous 7 days, Older), with New, search by title, and rename or delete from each
chat's menu; the URL names the open chat, and Project folds out the project summary. Consecutive
tool calls fold into one step line that opens to their cards; every message has Copy. Retry on
the last reply and Edit on the last message replace that turn: the new one continues from
exactly before it, and the old turn stays in the store, marked superseded. Each message
carries the editor's circuit, with its slider values and the Ask panel's observable as comments,
whenever it changed since the last message, so "this circuit" means what is on screen. A tool
call's circuit, and a ```qasm block in a reply, get "Load into editor"; the model never
changes the editor itself. Tool calls show as cards with their method, exactness and value (click for the
full reply), a running job shows a progress bar (the round button then stops the job), and the side panel is the
project's summary. "Show data" on a sweep, optimize or shots card plots the stored run (a
heatmap or line for a sweep, the optimiser's history, a counts histogram), read from the
store, so large arrays never pass through the model. The server also runs conversations with Claude over the qtless
tools, through its own agent loop over the Anthropic API: install the `ai` extra and save a key
in the IDE's AI → Settings… (or give one with `ANTHROPIC_API_KEY` or `ant auth login`). A new chat uses ai.toml's default model (see Settings;
Sonnet 5.5 without one), and the model picker next to the send button switches it, also in the
middle of a chat (from the next turn on); the tools run in the server's process and every model call's tokens are
kept in the store. `QTLESS_AI_FAKE=<mode>` (`echo`, `ghz`, `steps`, `hang` and others) runs a scripted model instead
(no key, no cost), as the browser checks in `bench/` do. Each conversation is a project in the store. The
API is `POST /api/chat/new`, `/api/chat/send` (server-sent events: a `chat` event first when
the message has no `id` and so creates the chat, text deltas and whole text, tool calls, results,
job progress; `editor` is the editor's QASM), `GET /api/chat/list`, `POST /api/chat/history`,
`/api/chat/rename`, `/api/chat/delete` (`send` with `replace: true` replaces the last turn),
`/api/chat/qasm` (a tool call's circuit as QASM) and `/api/chat/cancel` (stops the running job; a recorded run is kept as
`stopped`). The chat routes answer only this machine and your tailnet ([deploy.md](deploy.md)), even with `--host 0.0.0.0`.
`QTLESS_AI_LIVE=1 .venv/bin/python -m pytest -q -m ai_live tests/test_ai_live.py` runs one real turn (a few cents).

## Settings: ai.toml

The default model, effort, caps, providers and prices live in
`~/.config/qtless/ai.toml` (`QTLESS_AI_CONFIG` names another file). No file means one `anthropic`
provider with Sonnet, Opus and Haiku 5.5, Sonnet by default, effort `medium`, no caps:

```toml
default = "anthropic:claude-sonnet-5-5"   # "provider:model", a model id, or sonnet/opus/haiku
effort = "medium"                         # low, medium, high, xhigh or max

[budget]               # US dollars; omit a line for no cap
daily = 5.00
monthly = 100.00

[[provider]]
name = "anthropic"
kind = "anthropic"
models = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]
# workspace_id = "wrkspc_..."   # for a key that is not scoped to one workspace

[[provider]]           # any OpenAI-compatible server: OpenAI, OpenRouter, Ollama, llama.cpp, vLLM
name = "local"
kind = "openai"
base_url = "http://127.0.0.1:11434/v1"
key_env = ""           # the variable holding its key; "" when none is needed
models = ["qwen3-coder:30b"]   # pick it as local:qwen3-coder:30b
context = 32768        # its context window in tokens (default 32768; 200000 for anthropic and bedrock)

[[provider]]           # Claude on Amazon Bedrock (uv sync --extra ai-bedrock; pip: pip install 'qtless[ai-bedrock]')
name = "bedrock"
kind = "bedrock"
region = "us-east-1"
models = ["anthropic.claude-sonnet-5-5"]   # Bedrock's ids carry the anthropic. prefix
# aws_profile = "work" # sign with this AWS profile instead of a Bedrock API key

[prices]               # $ per million tokens; cache prices default to 0.1x and 1.25x input
"qwen3-coder:30b" = {input = 0, output = 0}
```

The file never holds a key. A key saved in AI → Settings… comes first: it is kept in
`~/.config/qtless/ai-keys.json` (`QTLESS_AI_KEYS` names another file), which only you can read
(a file others can read is refused until `chmod 600`), and no page or reply ever shows it again.
Without one, an `anthropic` provider uses `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` or an
`ant auth login` profile, and an `openai` one the variable `key_env` names (`OPENAI_API_KEY` when
it is not set). A `bedrock` provider calls the Messages API at `bedrock-mantle.<region>.api.aws`
with a Bedrock API key (saved, else `AWS_BEARER_TOKEN_BEDROCK` or the variable `key_env` names),
else signs each request with AWS credentials: its `aws_profile`, else the default chain
(`AWS_PROFILE`, `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`, `~/.aws`, an instance role), which
needs boto3 from the `ai-bedrock` extra. Its spend is counted at Claude's own prices (Bedrock's
regional endpoints cost 10% more; set `[prices]` for the `anthropic.` id to count that). In the IDE, AI → Settings… edits the default model, effort and caps, lists each
provider with whether it has a key and where it was found, and takes a key per provider (Save
key, Remove saved key). **Add provider** starts from Anthropic, OpenAI, Amazon Bedrock (region and
AWS profile instead of a base URL), Ollama (local, no key) or another OpenAI-compatible server;
**Fetch models** lists what the server offers before you save (for Bedrock, which lists none,
Claude's current Bedrock ids), and a click adds a model. **Edit** changes a provider (a rename takes its saved key and the
default along); **Remove** (clicked twice) drops it with its saved key. Prices are edited in the
file. **Test** checks a provider:
it lists the server's models (proving the address and the key; on Bedrock the turn proves them), then makes one short turn in
which the model must call a tool, since a model that only answers in words cannot run qtless's
tools. The result names what failed: `no_key`, `unreachable`, `auth`, `no_model`, `no_tools` or
`capped` (the turn is spend like any other, a fraction of a cent on a paid API, and is not made
when a cap is reached). A local model's first turn waits up to two minutes while it loads. A save writes the file anew and drops comments;
the last version you wrote by hand is kept as `ai.toml.bak` (later saves leave it alone); while the file does not parse, the dialog shows why and does
not save. The model picker next to the send button (the chat page, the editor's chat, the IDE's AI pane) picks the open chat's model. `GET /api/ai/providers` and
`POST /api/ai/settings` (`{default, effort, daily, monthly, providers}`, JSON only; a provider is
`{name, kind, models, base_url?, key_env?, workspace_id?, context?, was?}`, `was` naming the one it
edits) are the same over HTTP;
`POST /api/ai/key` (`{provider, key}`, an empty key removes it) saves a key and answers with the
providers, never the key. `POST /api/ai/test` (`{provider, model?, fetch_only?}`) runs Test;
with `{entry, key?}` it lists the models of a provider not yet saved, the key used for that call
only. A `base_url` with `user:password@` is refused (save the key instead); one written so by hand
is shown without them and kept while unchanged.

Chat and search wait for a **Test**: a provider is verified once it passes Test, and stays so
until its settings or key change (`ai-verified.json` beside `ai.toml` holds a hash, never a key).
Until one is, the AI pane shows "Set up AI…" in place of the composer, the model picker lists only
verified providers, and `search_start` in qtless-server answers `[not_set_up]` (a run queued
through qtless-mcp, which has no key to check, ends in the worker with `[not_set_up]` before any
round). `GET /api/ai/providers`
adds `verified` per provider and `ready`. A setup keyed through the environment before this needs
one Test after upgrading.

## Long chats

Each model call sends the chat so far. When that passes three quarters of the
model's context window (`context`), older tool results and then whole early turns are left out
of what the model sees, down to half the window, and the chat shows a note saying so; the
stored chat keeps everything. A call the API still finds too long is shortened again and made once
more.

## Spend and caps

Every model call is priced (built-in Claude prices, or `[prices]`) and kept in
the store, a stopped one too; a turn's footer shows its cost, and the IDE's status bar shows today
and this month (click it, or AI → Spend…, for a table by day, model and chat). The caps are
`[budget]` in ai.toml; days and months are the server's local calendar.

Before each model call the server compares this day's and month's spend with the caps; past one,
the turn ends with "[budget] daily cap of $5.00 reached" and where to raise it (AI → Settings…) (a running call is never cut off). A
model with no known price records its tokens and shows "price unknown". A file that does not
parse, or has a key it does not know (a `daily` outside `[budget]`, say), refuses every turn with
a `[config]` error rather than dropping a cap. `GET /api/ai/spend`
returns the same numbers.

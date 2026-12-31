# Scenario: a real autonomous search run under $1

A search run launched through MCP (`search_start` on the live `qtless-mcp`, over streamable
HTTP), run by the worker inside the live `qtless-server` with Claude Sonnet 5.5 through the API, on
2026-10-12. Project `m15-scenario`, run `6df139ae0c2b`.

## Setting

| | |
|---|---|
| Goal | find a recipe that beats QAOA on MaxCut at the same depth (the default) |
| Suite, p, protocol | `3reg-small`, p = 1, the default protocol (`e4bd793a38b7`) |
| Model, effort | `anthropic:claude-sonnet-5-5`, `high` (the effort is ai.toml's) |
| Caps | $1.00, 2 h, 10 rounds, stall after 3 rounds without a new keep |

## Result

| Status | Rounds | Spend | Time | Model calls | Tool calls | Kept | Decisions to review |
|---|---|---|---|---|---|---|---|
| finished (the agent ended it) | 2 (1 failed) | $0.080 | 8 min 23 s | 7 | 10 | `ma-qaoa` | 2 |

| Candidate | Recipe | dev mean ratio (vs QAOA) | held_out mean ratio (vs QAOA) | Agent | Suggested |
|---|---|---|---|---|---|
| `ma-qaoa` | per-edge γ, per-node β | 0.8346 (+0.0580 ± 0.0021) | 0.8196 (+0.0529 ± 0.0074) | keep | keep |
| `qaoa-nodebeta` | shared γ, per-node β | 0.7786 (+0.0020 ± 0.0006) | 0.7673 (+0.0006 ± 0.0004) | discard | keep |

**Round 1.** `recipe_help`, then two candidates in one message (`ma-qaoa`, `qaoa-nodebeta`),
both evaluated on dev in parallel, then `ma-qaoa` confirmed on held_out. The next model call
ended with `[bad_output] the model's tool input was not valid JSON`, so the round failed
before its decisions (note: "The round failed: …"). Nothing was lost: the evaluations were
stored.

**Round 2.** From the brief alone (ranked tables, round 1's note): keep `ma-qaoa` citing its dev
and held_out evaluations, evaluate `qaoa-nodebeta` on held_out, discard it, and
`search_finish` with the report: "Kept ma-qaoa … beats QAOA by +0.058 ± 0.002 on dev (12/12
wins) and +0.053 ± 0.007 on held_out. Discarded qaoa-nodebeta …: the gain is within noise on
held_out (+0.0006). Most of ma-qaoa's gain appears to come from the per-edge phase angles. …
Possible next steps: test at p=2, or check whether per-edge gamma alone with a shared beta gets
most of the gain."

The discard of `qaoa-nodebeta` goes against the suggested verdict (keep: better than QAOA on dev
by 3.3 standard errors); the agent's reason is that the gain is negligible at 7x the
parameters. That is what the person's review is for: both decisions are listed by
`search_review` and wait for it.

## Friction

1. **A failed round from an unparsable tool input** (round 1). The Anthropic adapter maps any
   `ValueError` from the SDK's eager tool-input parsing to `[bad_output]` and drops the parser's
   text, so the cause (cut-off stream, truncated input, invalid JSON) cannot be told from the
   store or the log; the call had 24 output tokens. One retry of the model call would have
   saved the round. Follow-up issue.
2. **The run finished at $0.08 of $1.00** with two next steps named in its own report (p = 2 is
   outside the setting; the γ-only ablation is inside it). `search_finish` is the agent's call
   by the spec, but the system prompt could ask it to finish only when nothing promising is
   left in the setting. Follow-up issue.
3. **This Claude Code session did not see the new MCP tools** until a restart (the tool list is
   read at session start); the run was launched with a small streamable-HTTP client instead.
   Expected; a deployment note, not an issue.
4. **The effort comes from ai.toml only** (`high` here): `search_start` has no `effort` input,
   though the run records one. Small; noted on the follow-up for the prompt.

## Success

The run completed 2 rounds within its caps, evaluated on dev and confirmed on held_out before
keeping, and both decisions are reviewable (`search_review` lists them with evidence and the
suggested verdict).

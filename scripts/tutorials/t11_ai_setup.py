"""Tutorial 11: setting up the AI: who uses a model, ai.toml, the key, prices and caps."""
TITLE = "Setting up the AI: models, the key and the caps"
SUMMARY = ("Who uses a model and who pays; choosing models in ai.toml; where the key is kept; "
           "what a call costs and the daily and monthly caps")


def cells(c):
    c.md("""
        # Setting up the AI: models, the key and the caps

        qtless runs without any AI. Its AI parts (the chat, *Ask about this cell*, search runs) call
        a model, and each call is paid for by the amount of text the model reads and writes. Setting
        up the AI means three choices: which models, which key, and how much it may spend. This
        tutorial has no cells to run; it walks through **AI → Settings…** and the file behind it.
    """)
    c.diagram("ai-setup", "Setting up the AI: who uses a model, the ai.toml file, where the key comes from, prices and caps")
    c.md("""
        ## Who uses a model, and who pays

        | Who | Runs in | Key | Caps |
        |---|---|---|---|
        | The chat in the IDE (and *Ask*, *Explain*, *Fix*) | qtless-server | qtless's | every call counts |
        | Autonomous search runs | qtless-server | qtless's | the caps, plus the run's own dollar cap |
        | Outside AI clients over MCP, such as Claude Code | the client | the client's own | qtless neither sees nor counts them |

        qtless-mcp only runs tools; the model and the bill belong to the client that calls it.

        ## Which models: the ai.toml file

        With no file, qtless uses one provider, Anthropic, with Claude Sonnet 5.5 as the default
        and Opus 5.5 and Haiku 5.5 to pick from; effort medium; no caps. The file lives at
        `~/.config/qtless/ai.toml`, or wherever `QTLESS_AI_CONFIG` points:

        ```toml
        default = "sonnet"
        effort = "medium"

        [budget]
        daily = 5
        monthly = 50

        [[provider]]
        name = "anthropic"
        kind = "anthropic"
        models = ["claude-sonnet-5-5", "claude-haiku-5-5"]

        [[provider]]
        name = "local"
        kind = "openai"
        base_url = "http://localhost:8000/v1"
        key_env = ""   # no key needed
        models = ["my-model"]
        ```

        A **provider** is a company or server that runs models: `anthropic`, or `openai` for
        anything that speaks OpenAI's protocol, such as a model server on this machine. Listing
        providers replaces the default one. A file with a mistake is an error, not silently
        skipped: a dropped cap would surprise you. The file never holds a key.

        **AI → Settings…** edits the default model, the effort and the caps in this file for you.

        ## Where the key comes from

        1. **Saved in AI → Settings…**: written to `ai-keys.json` beside `ai.toml`, a file only you
           can read. qtless refuses the file if others can read it.
        2. **Else the environment**: `ANTHROPIC_API_KEY`; for an `openai` provider, the variable its
           `key_env` names.

        Settings shows only *whether* a key was found and where ("saved in Settings", a variable
        name, or "none needed"). A key never comes back: not to the page, not in an error, a log or
        the store. Text that looks like a key is hidden even in error messages.

        ## What it costs, and the caps

        | Model | $ per million tokens read | $ per million tokens written |
        |---|---|---|
        | Opus 5.5 | 4 | 20 |
        | Sonnet 5.5 | 2 | 10 |
        | Haiku 5.5 | 0.10 | 0.50 |

        A token is about ¾ of a word. Sonnet reading 20,000 tokens and writing 1,000 costs
        $0.04 + $0.01 = $0.05. Every model call is recorded in the store (which chat or search run,
        model, tokens, dollars); the status bar shows today and this month, and **AI → Spend…**
        breaks it down by day, model and chat.

        The caps are checked before every model call, against all spend today and this month, every
        chat and search run together. When one is reached the turn ends with a message such as
        `[budget] daily cap of $5.00 reached`, saying how to raise it or when it resets.

        **Try this:** open **AI → Settings…** and look at where your key comes from. Set a daily cap
        of a dollar, ask the chat one question, then open **AI → Spend…** and find what it cost.
    """)

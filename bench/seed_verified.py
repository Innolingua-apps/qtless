"""Mark every provider in the current ai.toml verified, for the browser checks that run a server on
the scripted provider (QTLESS_AI_FAKE) and need the AI pane enabled. Run it with the server's
QTLESS_AI_CONFIG, QTLESS_AI_KEYS and QTLESS_AI_VERIFIED, before starting the server:
    QTLESS_AI_CONFIG=/tmp/ai.toml QTLESS_AI_VERIFIED=/tmp/ai-verified.json python bench/seed_verified.py
A real setup passes AI -> Settings -> Test instead."""
from qtless.ai import config, verified

for p in config.load_config().providers:
    verified.record(p, p.models[0])
    print("verified", p.name)

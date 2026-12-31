"""What the AI costs: per-call prices, the budget cap check and day/month
boundaries. Config (`[budget]`, `[prices]` in ai.toml) is loaded by
`ai.config`; import `Config` and `load_config` from there, not from here."""
from __future__ import annotations

from datetime import datetime, timezone

from .config import Config, config_path

USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")  # one call's token counts

# $ per million tokens; cache_write is the 5-minute rate (1.25x input). Haiku 5.5 costs more
# once the prompt (input + cache read + cache write) passes 100K tokens.
PRICES = {
    "claude-opus-5-5": {"input": 4, "output": 20, "cache_read": 0.20, "cache_write": 5.00},
    "claude-sonnet-5-5": {"input": 2, "output": 10, "cache_read": 0.20, "cache_write": 2.50},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
    "claude-fable-5-1": {"input": 10, "output": 50, "cache_read": 0.25, "cache_write": 12.50},
}
LONG_PROMPT = {"claude-haiku-5-5": (100_000, {"input": 0.50, "output": 2.50, "cache_read": 0.05,
                                              "cache_write": 0.625})}
def price(model: str, usage: dict, prices: dict | None = None) -> float | None:
    """One call's cost in dollars, or None when the model has no known price."""
    get = lambda k: int(usage.get(k) or 0)  # noqa: E731
    row = (prices or {}).get(model)
    model = model.removeprefix("anthropic.")  # Bedrock's ids; its global endpoint charges the same
    if row is not None:
        row = {"cache_read": row["input"] * 0.1, "cache_write": row["input"] * 1.25, **row}
    else:
        row = PRICES.get(model)
        if row is None:
            return None
        long = LONG_PROMPT.get(model)
        if long and get("input_tokens") + get("cache_read_tokens") + get("cache_write_tokens") > long[0]:
            row = long[1]
    return (get("input_tokens") * row["input"] + get("output_tokens") * row["output"]
            + get("cache_read_tokens") * row["cache_read"] + get("cache_write_tokens") * row["cache_write"]) / 1e6


def over_cap(today: float, month: float, cfg: Config) -> str | None:
    """The "[budget] …" message when spend has reached a cap, else None."""
    for name, spent, cap, when in (("daily", today, cfg.daily, "tomorrow"),
                                   ("monthly", month, cfg.monthly, "next month")):
        if cap is not None and spent >= cap:  # the Settings dialog edits the file
            return f"[budget] {name} cap of ${cap:.2f} reached\nNext: raise it in AI → Settings (or {config_path()}), or wait until {when}"
    return None


def day_starts(now: datetime | None = None) -> tuple[str, str]:
    """Local midnight today and on the 1st of this month, as UTC times in the store's format."""
    now = (now or datetime.now(timezone.utc)).astimezone()
    # naive local times, so each midnight gets its own offset (the 1st may be in daylight time)
    day, month = datetime(now.year, now.month, now.day), datetime(now.year, now.month, 1)
    return tuple(t.astimezone().astimezone(timezone.utc).isoformat(timespec="microseconds") for t in (day, month))

"""Prices, the [budget] and [prices] parts of ai.toml, and the cap check."""
from datetime import datetime, timezone

import pytest

from qtless.ai import spend
from qtless.ai.config import Config, ConfigError, load_config
from qtless.ai.spend import over_cap, price


def usage(i=0, o=0, r=0, w=0):
    return {"input_tokens": i, "output_tokens": o, "cache_read_tokens": r, "cache_write_tokens": w}


def test_a_sonnet_call_is_priced_from_the_built_in_table():
    assert price("claude-sonnet-5-5", usage(4, 24, 0, 13883)) == pytest.approx((2 * 4 + 10 * 24 + 2.5 * 13883) / 1e6)
    assert price("claude-opus-5-5", usage(1_000_000, 0, 1_000_000)) == pytest.approx(4 + 0.20)


def test_haiku_costs_more_past_a_100k_token_prompt():
    assert price("claude-haiku-5-5", usage(100_000)) == pytest.approx(0.01)
    assert price("claude-haiku-5-5", usage(50_000, 0, 50_001)) == pytest.approx((50_000 * 0.5 + 50_001 * 0.05) / 1e6)


def test_an_unknown_model_has_no_price():
    assert price("local-coder", usage(10, 10)) is None


def test_a_prices_entry_replaces_the_built_in_row_and_defaults_its_cache_prices():
    prices = {"claude-sonnet-5-5": {"input": 10, "output": 0}, "local-coder": {"input": 0, "output": 0}}
    assert price("claude-sonnet-5-5", usage(1_000_000, 5, 1_000_000, 1_000_000), prices) == pytest.approx(10 + 1 + 12.5)
    assert price("local-coder", usage(10, 10), prices) == 0


def test_no_file_means_no_caps(tmp_path):
    cfg = load_config(tmp_path / "ai.toml")
    assert (cfg.daily, cfg.monthly, cfg.prices) == (None, None, {})


def test_the_budget_and_prices_are_read(tmp_path):
    f = tmp_path / "ai.toml"
    f.write_text('default = "anthropic:claude-sonnet-5-5"\neffort = "medium"\n[[provider]]\nname = "anthropic"\n'
                 'kind = "anthropic"\nmodels = ["claude-sonnet-5-5"]\n[budget]\ndaily = 5\nmonthly = 100.5\n'
                 '[prices]\n"local-coder" = {input = 0, output = 0}\n')
    cfg = load_config(f)
    assert (cfg.daily, cfg.monthly, cfg.prices) == (5.0, 100.5, {"local-coder": {"input": 0, "output": 0}})


def test_the_path_comes_from_qtless_ai_config(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(tmp_path / "x.toml"))
    assert spend.config_path() == tmp_path / "x.toml"
    monkeypatch.delenv("QTLESS_AI_CONFIG")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert spend.config_path() == tmp_path / ".config" / "qtless" / "ai.toml"


@pytest.mark.parametrize("text, said", [
    ("[budget]\ndaly = 5\n", "daly"),
    ('[budget]\ndaily = "x"\n', "daily"),
    ("[budget]\ndaily = -1\n", "daily"),
    ("[budget\n", "ai.toml"),
    ('[prices]\n"m" = {input = 1}\n', "output"),
    ("daily = 5\n", "daily"),                  # a cap outside [budget] would be ignored
    ("[Budget]\ndaily = 1\n", "Budget"),
    ("[budget]\ndaily = nan\n", "daily"),     # nan compares false: the cap would never fire
    ("[budget]\nmonthly = inf\n", "monthly"),
])
def test_a_bad_file_is_refused_not_ignored(tmp_path, text, said):
    f = tmp_path / "ai.toml"
    f.write_text(text)
    with pytest.raises(ConfigError, match=r"^\[config\] .*" + said):
        load_config(f)


def test_over_cap_names_the_cap():
    cfg = Config(5.0, 100.0, {})
    assert over_cap(4.99, 50, cfg) is None
    assert over_cap(5.0, 50, cfg) == ("[budget] daily cap of $5.00 reached\n"
                                      f"Next: raise it in AI → Settings (or {spend.config_path()}), or wait until tomorrow")
    assert over_cap(1, 100.0, cfg).startswith("[budget] monthly cap of $100.00 reached\nNext: ")
    assert over_cap(1, 100.0, cfg).endswith("or wait until next month")
    assert over_cap(1e9, 1e9, Config(None, None, {})) is None


def test_day_and_month_start_at_local_midnight(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    import time
    time.tzset()
    try:
        now = datetime(2026, 10, 11, 22, 40, tzinfo=timezone.utc).astimezone()  # 18:40 local
        day, month = spend.day_starts(now)
        assert day == "2026-10-11T04:00:00.000000+00:00" and month == "2026-10-01T04:00:00.000000+00:00"
        # across the change from daylight time: the 1st keeps its own offset
        day, month = spend.day_starts(datetime(2026, 11, 20, 17, 0, tzinfo=timezone.utc))
        assert day == "2026-11-20T05:00:00.000000+00:00" and month == "2026-11-01T04:00:00.000000+00:00"
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()

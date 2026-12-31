"""ai.toml: the default model, effort, budget, providers and prices.

`QTLESS_AI_CONFIG` names the file, else ~/.config/qtless/ai.toml. No file means the defaults:
one `anthropic` provider with the current Claude models, Sonnet by default, effort medium, no
caps. A file that does not parse, or has a key this reader does not know, is an error rather
than a default: a cap or provider silently dropped would surprise the person. The file never
holds a key: a provider names the environment variable that does (`key_env`), or the Anthropic
SDK finds one itself (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an `ant` profile); a key typed in
AI → Settings (keys.py) comes first."""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .keys import key_status  # noqa: F401 - re-exported: the routes and tools import it from here
from .providers import ALIASES

try:
    import tomllib
except ImportError:  # Python 3.10
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None

EFFORTS = ("low", "medium", "high", "xhigh", "max")
PROVIDER_KINDS = ("anthropic", "openai", "bedrock")
CLAUDE_MODELS = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5")
PROVIDER_KEYS = ("name", "kind", "models", "base_url", "key_env", "workspace_id", "context", "region", "aws_profile")
BEDROCK_MODELS = ("anthropic.claude-sonnet-5-5", "anthropic.claude-opus-5-5", "anthropic.claude-haiku-5-5")
REGION = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d$")
BUDGET_KEYS = ("daily", "monthly")
TOP_KEYS = ("default", "effort", "budget", "provider", "prices")
PRICE_KEYS = ("input", "output", "cache_read", "cache_write")


KEYLIKE = re.compile(r"sk-[A-Za-z0-9_-]{8,}|[A-Za-z0-9_-]{40,}")


def shown(v) -> str:
    """A value a person sent, for an error message: shortened, and never what looks like an API
    key (one pasted into the wrong field must not come back in the page)."""
    s = str(v)
    if KEYLIKE.search(s):
        return "(a value that looks like an API key, not shown)"
    return repr(s if len(s) <= 60 else s[:60] + "…")


class ConfigError(Exception):
    """ai.toml cannot be used: "[config] ai.toml: …" (or "[unknown_model] …" from model_for)."""


@dataclass(frozen=True)
class Provider:
    name: str
    kind: str
    models: tuple = ()
    base_url: str | None = None
    key_env: str | None = None   # the variable that holds the key; "" when none is needed
    workspace_id: str | None = None  # anthropic: for a key not scoped to a workspace
    context: int | None = None  # the models' context window in tokens; None: the kind's default
    region: str | None = None  # bedrock: the AWS region its endpoint is in
    aws_profile: str | None = None  # bedrock: sign with this AWS profile (when no Bedrock API key is set)


DEFAULT_PROVIDERS = (Provider("anthropic", "anthropic", CLAUDE_MODELS),)


@dataclass(frozen=True)
class Config:
    daily: float | None = None
    monthly: float | None = None
    prices: dict = field(default_factory=dict)
    default: str = "anthropic:claude-sonnet-5-5"
    effort: str = "medium"
    providers: tuple = DEFAULT_PROVIDERS

    def model_for(self, name: str | None) -> tuple[Provider, str]:
        """The provider and model id for "provider:model", a model id or an alias; None or ""
        is the default."""
        name = (name or "").strip() or self.default
        # split at the first ":" only when a provider has that name: a model id may hold one (qwen3-coder:30b)
        want, _, model = name.partition(":")
        if not any(p.name == want for p in self.providers):
            want, model = "", name
        model = ALIASES.get(model, model)
        for p in self.providers:
            if (not want or p.name == want) and model in p.models:
                return p, model
        listed = ", ".join(f"{p.name}:{m}" for p in self.providers for m in p.models)
        raise ConfigError(f"[unknown_model] no provider in ai.toml serves {shown(name)}\n"
                          f"Next: use one of {listed}, or add it to a [[provider]] in {config_path()}")

    @property
    def default_model(self) -> str:
        return self.model_for(None)[1]


def config_path() -> Path:
    env = os.environ.get("QTLESS_AI_CONFIG")
    return Path(env) if env else Path.home() / ".config" / "qtless" / "ai.toml"


def is_amount(v) -> bool:
    """A number of dollars >= 0."""
    return not (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0)


def _amount(where: str, v) -> float:
    if not is_amount(v):
        raise ConfigError(f"[config] ai.toml: {where} must be a number of dollars >= 0, not {v!r}")
    return float(v)


def load_config(path: Path | str | None = None) -> Config:
    """The whole file; no file means the defaults (see the module docstring)."""
    path = Path(path) if path else config_path()
    if not path.exists():
        return Config()
    if tomllib is None:
        raise ConfigError("[config] ai.toml: reading it on Python 3.10 needs the tomli package")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ConfigError(f"[config] ai.toml ({path}): {e}") from None
    unknown = sorted(set(data) - set(TOP_KEYS))
    if unknown:  # a cap written outside [budget] (or under [Budget]) would be no cap at all
        raise ConfigError(f"[config] ai.toml: unknown {', '.join(unknown)}; "
                          f"the file takes {', '.join(TOP_KEYS)} (caps go under [budget])")
    budget = data.get("budget", {})
    if not isinstance(budget, dict):
        raise ConfigError("[config] ai.toml: [budget] must be a table")
    unknown = sorted(set(budget) - set(BUDGET_KEYS))
    if unknown:
        raise ConfigError(f"[config] ai.toml: [budget] has {', '.join(unknown)}; "
                          f"it takes {' and '.join(BUDGET_KEYS)}")
    caps = {k: _amount(f"[budget] {k}", budget[k]) for k in BUDGET_KEYS if k in budget}
    prices = {}
    if not isinstance(data.get("prices", {}), dict):
        raise ConfigError("[config] ai.toml: [prices] must be a table")
    for model, row in data.get("prices", {}).items():
        if not isinstance(row, dict) or "input" not in row or "output" not in row:
            raise ConfigError(f"[config] ai.toml: [prices] {model!r} needs input and output "
                              "($ per million tokens)")
        extra = sorted(set(row) - set(PRICE_KEYS))
        if extra:
            raise ConfigError(f"[config] ai.toml: [prices] {model!r} has {', '.join(extra)}; "
                              f"it takes {', '.join(PRICE_KEYS)}")
        prices[model] = {k: _amount(f"[prices] {model!r} {k}", v) for k, v in row.items()}
    providers = _providers(data.get("provider"))
    effort = data.get("effort", "medium")
    if effort not in EFFORTS:
        raise ConfigError(f"[config] ai.toml: effort {effort!r}; use one of {', '.join(EFFORTS)}")
    default = data.get("default", f"{providers[0].name}:{providers[0].models[0]}")
    if not isinstance(default, str):
        raise ConfigError("[config] ai.toml: default must be a string, \"provider:model\"")
    cfg = Config(caps.get("daily"), caps.get("monthly"), prices, default, effort, providers)
    try:
        cfg.model_for(None)
    except ConfigError as e:
        raise ConfigError(f"[config] ai.toml: default {default!r} is not a model of any provider") from e
    return cfg


def _providers(blocks) -> tuple:
    if blocks is None:
        return DEFAULT_PROVIDERS
    if not isinstance(blocks, list) or not blocks:
        raise ConfigError("[config] ai.toml: provider must be [[provider]] blocks")
    out, names = [], set()
    for b in blocks:
        if not isinstance(b, dict):
            raise ConfigError("[config] ai.toml: provider must be [[provider]] blocks")
        name = b.get("name")
        if not isinstance(name, str) or not name or ":" in name:
            raise ConfigError(f"[config] ai.toml: a [[provider]] needs a name (no ':'), not {name!r}")
        extra = sorted(set(b) - set(PROVIDER_KEYS))
        if extra:  # api_key among them: keys are never written here
            raise ConfigError(f"[config] ai.toml: [[provider]] {name!r} has {', '.join(extra)}; "
                              f"it takes {', '.join(PROVIDER_KEYS)} (a key goes in the variable key_env names)")
        kind = b.get("kind")
        if kind not in PROVIDER_KINDS:
            raise ConfigError(f"[config] ai.toml: [[provider]] {name!r}: kind {kind!r}; use one of {', '.join(PROVIDER_KINDS)}")
        models = b.get("models")
        if not isinstance(models, list) or not models or not all(isinstance(m, str) and m for m in models):
            raise ConfigError(f"[config] ai.toml: [[provider]] {name!r} needs models, a list of model ids")
        if kind == "openai" and not isinstance(b.get("base_url"), str):
            raise ConfigError(f"[config] ai.toml: [[provider]] {name!r} (kind openai) needs base_url")
        for k in ("base_url", "key_env", "workspace_id", "region", "aws_profile"):
            if k in b and not isinstance(b[k], str):
                raise ConfigError(f"[config] ai.toml: [[provider]] {name!r}: {k} must be a string")
        if kind == "bedrock" and not isinstance(b.get("region"), str):
            raise ConfigError(f"[config] ai.toml: [[provider]] {name!r} (kind bedrock) needs region, e.g. us-east-1")
        if kind == "bedrock" and not REGION.match(b["region"]):
            raise ConfigError(f"[config] ai.toml: [[provider]] {name!r}: region {shown(b['region'])} is not an AWS "
                              "region such as us-east-1")
        if kind != "bedrock" and ("region" in b or "aws_profile" in b):
            raise ConfigError(f"[config] ai.toml: [[provider]] {name!r}: region and aws_profile are for kind bedrock")
        ctx = b.get("context")
        if ctx is not None and (isinstance(ctx, bool) or not isinstance(ctx, int) or ctx < 1000):
            raise ConfigError(f"[config] ai.toml: [[provider]] {name!r}: context must be a whole number of tokens, "
                              "at least 1000")
        if name in names:
            raise ConfigError(f"[config] ai.toml: provider {name!r} is named twice")
        names.add(name)
        out.append(Provider(name, kind, tuple(models), b.get("base_url"), b.get("key_env"), b.get("workspace_id"), ctx,
                            b.get("region"), b.get("aws_profile")))
    return tuple(out)

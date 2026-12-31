"""The AI settings routes, /api/ai/*: ai.toml as the Settings dialog shows and edits it, a
provider's key (saved, never shown), the Test button and the spend. Private, and the POSTs JSON
only: a page elsewhere must not change the settings or spend money with a form post."""
from __future__ import annotations

import os

from .chat import chats
from .route import ApiError, Route


def api_ai_spend(body):
    from ..ai import config, spend
    from ..store import Store

    try:
        cfg, error = config.load_config(), None
    except config.ConfigError as e:
        cfg, error = config.Config(), str(e)
    day, month = spend.day_starts()
    with Store(chats().home) as s:
        out = {**s.spend_totals(day, month), "caps": {"daily": cfg.daily, "monthly": cfg.monthly},
               "config_error": error}
        return out if body.get("totals") == "1" else {**out, **s.spend_summary(month)}


def api_ai_providers(_body):
    """ai.toml as the Settings dialog shows it; a key's status, never its value."""
    from ..ai import config, settings, verified

    try:
        cfg, error = config.load_config(), None
    except config.ConfigError as e:  # no providers then: the built-in one is not what the file says
        cfg, error = config.Config(providers=()), str(e)
    default_model = (cfg if cfg.providers else config.Config()).default_model
    shown = [{"p": p, **_usable(p), "verified": verified.is_verified(p)} for p in cfg.providers]
    return {"ready": any(x["usable"] and x["verified"] for x in shown),
            "path": str(config.config_path()), "default": cfg.default, "default_model": default_model,
            "effort": cfg.effort,
            "efforts": list(config.EFFORTS), "budget": {"daily": cfg.daily, "monthly": cfg.monthly},
            "providers": [{"name": p.name, "kind": p.kind, "models": list(p.models),
                           "base_url": settings.no_userinfo(p.base_url), "key_env": p.key_env,
                           "workspace_id": p.workspace_id, "context": p.context,
                           "region": p.region, "aws_profile": p.aws_profile,
                           "usable": x["usable"], "why": x["why"], "verified": x["verified"],
                           "key": config.key_status(p)} for x in shown for p in [x["p"]]],
            "prices": cfg.prices, "config_error": error}


def _usable(p) -> dict:
    """Whether turns can run on provider `p`: its kind's SDK is installed."""
    import importlib.util

    pkg, extra = {"anthropic": ("anthropic", "ai"), "bedrock": ("anthropic", "ai-bedrock")}.get(p.kind, ("openai", "ai-openai"))
    if importlib.util.find_spec(pkg) is None:
        return {"usable": False, "why": f"the {pkg} package is not installed: uv sync --extra {extra} (pip: pip install 'qtless[{extra}]')"}
    if p.kind == "bedrock" and importlib.util.find_spec("boto3") is None:  # only signing with AWS credentials needs it
        from ..ai import config, keys

        source = config.key_status(p)["source"] or ""
        if source == "saved in Settings" or source == keys.bedrock_var(p):
            return {"usable": True, "why": None}
        return {"usable": False, "why": "signing with AWS credentials needs boto3: uv sync --extra ai-bedrock "
                                        "(pip: pip install 'qtless[ai-bedrock]'), or save a Bedrock API key"}
    return {"usable": True, "why": None}


def api_ai_settings(body):
    from ..ai import config, settings

    try:
        settings.save_settings(body)
    except config.ConfigError as e:  # a file that does not parse is the person's to fix by hand
        raise ApiError(str(e), 409 if str(e).startswith("[config]") else 400) from None
    return api_ai_providers(None)


def api_ai_key(body):
    """Save or clear (key "") a provider's key; the reply is the providers view, which never
    holds a key."""
    from ..ai import config, keys

    if not isinstance(body, dict) or not isinstance(body.get("provider"), str) or "key" not in body:
        raise ApiError("[settings] send {provider, key}; an empty key clears it", 400)
    try:
        names = {p.name for p in config.load_config().providers}
    except config.ConfigError as e:
        raise ApiError(str(e), 409) from None
    if body["provider"] not in names:
        raise ApiError(f"[settings] no provider {config.shown(body['provider'])} in ai.toml", 400)
    try:
        keys.set_key(body["provider"], body["key"])
    except keys.KeyStoreError as e:
        raise ApiError(str(e), 409 if str(e).startswith("[config]") else 400) from None
    return api_ai_providers(None)


def api_ai_test(body):
    """AI → Settings' Test: {provider, model?, fetch_only?} -> probe.run_test's result. The
    turn's tokens are spend like any turn's; a pass records the provider as verified.
    {entry, key?} instead lists the models of a provider being edited, not yet saved (`entry`
    as Settings sends it, `was` naming the one it edits); `key` serves that call only."""
    import anyio

    from ..ai import config, probe, spend, verified
    from ..ai.fake import scripted
    from ..store import Store

    if isinstance(body, dict) and "entry" in body:
        return _test_entry(body)
    if not isinstance(body, dict) or not isinstance(body.get("provider"), str):
        raise ApiError("[settings] send {provider, model?} or {entry, key?}", 400)
    model = body.get("model")
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise ApiError("[settings] model is a model name", 400)
    try:
        cfg = config.load_config()
    except config.ConfigError as e:
        raise ApiError(str(e), 409) from None
    p = next((x for x in cfg.providers if x.name == body["provider"]), None)
    if p is None:
        raise ApiError(f"[settings] no provider {config.shown(body['provider'])} in ai.toml", 400)
    fake = os.environ.get("QTLESS_AI_FAKE")
    home = chats().home

    def caps():
        with Store(home) as s:
            t = s.spend_totals(*spend.day_starts())
        return spend.over_cap(t["today"], t["month"], cfg)

    def book(model, usage):
        with Store(home) as s:
            s.add_spend(None, None, p.name, model, usage, spend.price(model, usage, cfg.prices))

    res = anyio.run(lambda: probe.run_test(p, model, provider=scripted(fake) if fake else None,
                                           fetch_only=bool(body.get("fetch_only")), before_call=caps, on_usage=book))
    if res["ok"] and not body.get("fetch_only"):
        verified.record(p, res["model"])
    return res


def _test_entry(body):
    import anyio

    from ..ai import config, keys, probe, settings
    from ..ai.providers import ProviderError, make

    key = body.get("key") or None
    if key is not None and (not isinstance(key, str) or len(key) > keys.MAX_KEY
                            or any(c.isspace() or not c.isprintable() for c in key)):
        raise ApiError("[settings] that is not a key: one line, without spaces", 400)
    try:
        cfg = config.load_config()
    except config.ConfigError as e:
        raise ApiError(str(e), 409) from None
    entry = body["entry"]
    if isinstance(entry, dict) and not entry.get("models"):  # fetching is how a new provider finds them
        entry = {**entry, "models": ["(none yet)"]}
    try:
        (p,), _, _ = settings.edited_providers([entry], cfg.providers)
    except config.ConfigError as e:
        raise ApiError(str(e), 400) from None
    was = entry.get("was") if isinstance(entry, dict) else None
    try:
        if key is None and isinstance(was, str):
            key = keys.stored_key(was)
        provider = make(p, key=key)
    except (ProviderError, keys.KeyStoreError) as e:
        return {"ok": False, "model": None, "models": [], "error": str(e),
                "steps": [{"step": "reach", "ok": False, "ms": 0, "detail": "not started"}]}
    return anyio.run(lambda: probe.run_test(p, provider=provider, fetch_only=True))


_JSON = "AI settings requests are application/json"
ROUTES = {
    ("GET", "/api/ai/spend"): Route(api_ai_spend, private=True),
    ("GET", "/api/ai/providers"): Route(api_ai_providers, private=True),
    ("POST", "/api/ai/settings"): Route(api_ai_settings, private=True, json_only=_JSON),
    ("POST", "/api/ai/key"): Route(api_ai_key, private=True, json_only=_JSON),
    ("POST", "/api/ai/test"): Route(api_ai_test, private=True, json_only=_JSON),
}

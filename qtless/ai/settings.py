"""The Settings writer: AI → Settings edits ai.toml (default model, effort, caps, providers) and
writes it back so that config.load_config reads the same Config. Keys are never written here
(keys.py); a renamed or removed provider takes its saved key and Test along."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

from .config import (
    BUDGET_KEYS,
    DEFAULT_PROVIDERS,
    EFFORTS,
    Config,
    ConfigError,
    _providers,
    config_path,
    is_amount,
    load_config,
    shown,
)

SETTINGS_KEYS = ("default", "effort", "daily", "monthly", "providers")  # what AI → Settings edits
WRITTEN = "# qtless AI settings, written by AI → Settings"  # first line of a file this module wrote


def no_userinfo(url):
    """A base_url without user:password@, which would be a credential on the page."""
    if not url:
        return url
    from urllib.parse import urlsplit, urlunsplit

    u = urlsplit(url)
    return urlunsplit(u._replace(netloc=u.netloc.rpartition("@")[2]))


def edited_providers(entries, old: tuple) -> tuple[tuple, dict, set]:
    """Settings' provider list -> (providers, {old name: new name}, removed names). An entry
    may name the provider it edits with `was`; its base_url arrives as the page showed it
    (no_userinfo), so an unchanged one keeps the credentials written by hand."""
    if not isinstance(entries, list) or not entries:
        raise ConfigError("[settings] providers: send a list of at least one provider")
    by_name = {p.name: p for p in old}
    blocks, renamed = [], {}
    for e in entries:
        if not isinstance(e, dict):
            raise ConfigError(f"[settings] providers: a provider is an object, not {shown(e)}")
        e = {k: v for k, v in e.items() if v is not None}
        was = e.pop("was", None)
        before = by_name.get(was) if isinstance(was, str) else None
        url = e.get("base_url")
        if isinstance(url, str) and url != no_userinfo(url):  # never echoed: it holds a password
            raise ConfigError(f"[settings] providers: {shown(e.get('name'))}: base_url must not hold "
                              "user:password@; save the key instead")
        if before is not None and before.base_url and url == no_userinfo(before.base_url):
            e["base_url"] = before.base_url
        blocks.append(e)
        if before is not None and isinstance(e.get("name"), str) and e["name"] != was:
            renamed[was] = e["name"]
    try:
        new = _providers(blocks)
    except ConfigError as err:
        raise ConfigError(str(err).replace("[config] ai.toml: ", "[settings] providers: ", 1)
                          .replace(" (a key goes in the variable key_env names)", " (save a key with Save key)")) from None
    names = {p.name for p in new}
    removed = set(by_name) - names - set(renamed)
    return new, renamed, removed


def save_settings(updates: dict, path: Path | str | None = None) -> Config:
    """Set the default model, effort, caps (a cap None removes it) and providers, and write the
    file; the prices are written back as they were read. A provider renamed (`was`) takes its
    saved key and the default along; one removed loses its saved key; either loses its Test. The old file is kept as
    ai.toml.bak (the last hand-written one: later saves leave it); comments are not kept.
    "[settings] …" for an update this refuses, "[config] …" when the file on disk does not parse
    (writing over it would lose what the person wrote)."""
    path = Path(path) if path else config_path()
    if not isinstance(updates, dict):
        raise ConfigError("[settings] send an object of settings")
    bad = sorted(set(updates) - set(SETTINGS_KEYS))
    if bad:
        raise ConfigError(f"[settings] cannot set {', '.join(bad)}; Settings sets {', '.join(SETTINGS_KEYS)} "
                          f"(prices are edited in {path}; keys are saved with Save key)")
    before = path.read_bytes() if path.exists() else None  # a hand edit meanwhile is not overwritten
    cfg = load_config(path)
    for k in ("daily", "monthly"):
        if updates.get(k) is not None and not is_amount(updates[k]):
            raise ConfigError(f"[settings] the {k} cap must be a number of dollars >= 0 (or none), not {updates[k]!r}")
    if "effort" in updates and updates["effort"] not in EFFORTS:
        raise ConfigError(f"[settings] effort {shown(updates['effort'])}; use one of {', '.join(EFFORTS)}")
    updates, renamed, removed = dict(updates), {}, set()
    if "providers" in updates:
        updates["providers"], renamed, removed = edited_providers(updates["providers"], cfg.providers)
        head = cfg.default.partition(":")[0]
        if "default" not in updates and head in renamed:
            updates["default"] = renamed[head] + cfg.default[len(head):]
    new = replace(cfg, **{k: float(v) if k in ("daily", "monthly") and v is not None else v
                          for k, v in updates.items()})
    if not isinstance(new.default, str) or not new.default.strip():
        raise ConfigError("[settings] default must be a model name")
    try:
        new.model_for(None)
    except ConfigError as e:
        raise ConfigError("[settings] default: " + str(e)) from None
    path = path.resolve()  # a symlinked file (dotfiles) is written where it lives
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ai.toml.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(_dump(new))
        try:
            same = load_config(tmp) == new  # the writer and the reader must agree before anything is replaced
        except ConfigError:
            same = False
        if not same:
            raise ConfigError("[settings] the file written does not read back the same; nothing was changed")
        if (path.read_bytes() if path.exists() else None) != before:
            raise ConfigError("[settings] ai.toml changed while saving (edited by hand?); nothing was changed: "
                              "open Settings again")
        if path.exists():
            with open(path, encoding="utf-8") as f:
                ours = f.readline().startswith(WRITTEN)
            if not ours:  # the backup is the file as written by hand, not the previous save
                shutil.copy2(path, path.with_name(path.name + ".bak"))
            os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    _follow(renamed, removed)
    return new


def _follow(renamed: dict, removed: set) -> None:
    """Move a renamed provider's saved key, drop a removed one's; both lose their Test."""
    from . import keys, verified

    for was, name in renamed.items():
        key = keys.stored_key(was)
        if key:
            keys.set_key(name, key)
            keys.set_key(was, "")
        verified.forget(was)
    for name in removed:
        keys.set_key(name, "")
        verified.forget(name)


def _s(v: str) -> str:
    # a TOML basic string for anything a person types; JSON leaves DEL raw, which TOML refuses
    return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")


def _dump(cfg: Config) -> str:
    out = [WRITTEN + "; the file as last written by hand",
           "# is kept as ai.toml.bak. Never put an API key here.", "",
           f"default = {_s(cfg.default)}", f"effort = {_s(cfg.effort)}"]
    caps = [(k, getattr(cfg, k)) for k in BUDGET_KEYS if getattr(cfg, k) is not None]
    if caps:
        out += ["", "[budget]               # US dollars; omit a line for no cap"]
        out += [f"{k} = {v!r}" for k, v in caps]
    if cfg.providers != DEFAULT_PROVIDERS:
        for p in cfg.providers:
            out += ["", "[[provider]]", f"name = {_s(p.name)}", f"kind = {_s(p.kind)}",
                    f"models = [{', '.join(_s(m) for m in p.models)}]"]
            out += [f"{k} = {_s(getattr(p, k))}" for k in ("base_url", "key_env", "workspace_id", "region", "aws_profile")
                    if getattr(p, k) is not None]
            out += [f"context = {p.context}"] if p.context is not None else []
    if cfg.prices:
        out += ["", "[prices]                # $ per million tokens"]
        out += [f"{_s(m)} = {{{', '.join(f'{k} = {v!r}' for k, v in row.items())}}}" for m, row in cfg.prices.items()]
    return "\n".join(out) + "\n"

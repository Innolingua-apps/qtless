"""API keys typed in AI → Settings: {"<provider name>": "<key>"} in a file only its owner reads.

`QTLESS_AI_KEYS` names the file, else ~/.config/qtless/ai-keys.json, beside ai.toml (which never
holds a key). A provider's saved key comes before the environment (key_status,
providers.for_model). A key never appears in an error, a log line or a reply: errors name the
provider and what is wrong, never the text."""
from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Provider

MAX_KEY = 2000


class KeyStoreError(Exception):
    """"[config] …" for a file that cannot be used, "[settings] …" for a key that is refused."""


def keys_path() -> Path:
    env = os.environ.get("QTLESS_AI_KEYS")
    return Path(env) if env else Path.home() / ".config" / "qtless" / "ai-keys.json"


def load_keys(path: Path | str | None = None) -> dict[str, str]:
    path = Path(path) if path else keys_path()
    try:
        with open(path, "rb") as f:
            mode = stat.S_IMODE(os.fstat(f.fileno()).st_mode)
            if mode & 0o077:
                raise KeyStoreError(f"[config] {path} can be read by other users, so its keys are not used\n"
                                    f"Next: chmod 600 {path}, or save the keys again in AI → Settings")
            raw = f.read()
    except FileNotFoundError:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:  # the parser's message would quote the text, and the text is keys
        data = None
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
        raise KeyStoreError(f"[config] {path} is not a JSON object of provider names and keys\n"
                            f"Next: delete it and save the keys again in AI → Settings")
    return data


def stored_key(provider: str, path: Path | str | None = None) -> str | None:
    return load_keys(path).get(provider) or None


def set_key(provider: str, key, path: Path | str | None = None) -> None:
    """Save `provider`'s key; "" removes it."""
    if not isinstance(key, str):
        raise KeyStoreError("[settings] a key is text")
    key = key.strip()
    if len(key) > MAX_KEY or any(c.isspace() or not c.isprintable() for c in key):
        raise KeyStoreError(f"[settings] that is not a key for {provider}: a key is one line of at most "
                            f"{MAX_KEY} characters, without spaces")
    path = (Path(path) if path else keys_path())
    have = load_keys(path)
    if key:
        have[provider] = key
    elif provider in have:
        del have[provider]
    else:
        return
    path = path.resolve()
    if not path.parent.exists():
        path.parent.mkdir(mode=0o700, parents=True)
    fd, tmp = tempfile.mkstemp(prefix=".ai-keys.", dir=path.parent)  # created 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(have, f, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


ANTHROPIC_HOW = ("save a key here, or set ANTHROPIC_API_KEY in qtless-server's environment (or run "
                 "`ant auth login`) and restart qtless-server")
BEDROCK_HOW = ("save a Bedrock API key here, or set AWS_BEARER_TOKEN_BEDROCK (or AWS credentials) in "
               "qtless-server's environment and restart qtless-server, or name an AWS profile in the provider")


ANTHROPIC_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def bedrock_var(p: Provider) -> str | None:
    """The variable that holds a bedrock provider's Bedrock API key (key_env; "" for none)."""
    return "AWS_BEARER_TOKEN_BEDROCK" if p.key_env is None else (p.key_env or None)


def key_var(p: Provider) -> str | None:
    """The one variable that holds `p`'s key (bedrock, openai kinds); None when none is needed."""
    if p.kind == "bedrock":
        return bedrock_var(p)
    return "OPENAI_API_KEY" if p.key_env is None else (p.key_env or None)


def _saved(p: Provider) -> str | None:
    """The key saved in Settings; KeyStoreError when the file cannot be used."""
    return stored_key(p.name)


def key_status(p: Provider) -> dict:
    """Whether `p` has a key: {found, source, how}. `source` names where it was found (a
    variable, "ant profile", "none needed", "saved in Settings"), never the key itself."""
    try:
        if _saved(p):
            return {"found": True, "source": "saved in Settings", "how": "AI → Settings"}
    except KeyStoreError as e:
        return {"found": False, "source": None, "how": str(e)}
    if p.kind == "anthropic":
        how = ANTHROPIC_HOW
        for var in ANTHROPIC_VARS:
            if os.environ.get(var):
                return {"found": True, "source": var, "how": how}
        try:
            from anthropic.lib.credentials import default_credentials
            found = default_credentials() is not None
        except ImportError:
            return {"found": False, "source": None, "how": "uv sync --extra ai (pip: pip install 'qtless[ai]'), then " + how}
        except Exception:  # noqa: BLE001 - an explicitly named profile that does not load: no usable key
            found = False
        return {"found": found, "source": "ant profile" if found else None, "how": how}
    var = key_var(p)
    if p.kind == "bedrock":  # a Bedrock API key, else AWS credentials signing each request
        if var and os.environ.get(var):
            return {"found": True, "source": var, "how": BEDROCK_HOW}
        profile = p.aws_profile or os.environ.get("AWS_PROFILE")
        if profile:
            return {"found": True, "source": f"AWS profile {profile}", "how": BEDROCK_HOW}
        if os.environ.get("AWS_ACCESS_KEY_ID") and os.environ.get("AWS_SECRET_ACCESS_KEY"):
            return {"found": True, "source": "AWS credentials", "how": BEDROCK_HOW}
        return {"found": False, "source": None, "how": BEDROCK_HOW}
    if not var:
        return {"found": True, "source": "none needed", "how": ""}
    how = f"save a key here, or set {var} in qtless-server's environment and restart qtless-server"
    return {"found": bool(os.environ.get(var)), "source": var if os.environ.get(var) else None, "how": how}


def key_in_use(p: Provider) -> str:
    """The key a call to `p` would send, for a fingerprint (verified.py) and never for display:
    the saved one, else the variable's; "" for an `ant` profile, AWS credentials or none."""
    try:
        saved = _saved(p)
    except KeyStoreError:
        saved = None
    if saved:
        return saved
    if p.kind == "anthropic":
        return next((os.environ[v] for v in ANTHROPIC_VARS if os.environ.get(v)), "")
    var = key_var(p)
    return os.environ.get(var, "") if var else ""

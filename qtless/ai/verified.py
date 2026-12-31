"""Which providers passed AI → Settings' Test with the settings and key they have now.

`QTLESS_AI_VERIFIED` names the file, else ~/.config/qtless/ai-verified.json:
{"<provider name>": {"fingerprint", "model", "at"}}. The fingerprint is a SHA-256 over the
provider's entry in ai.toml and its key, so editing either un-verifies it; the file holds no key."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

from .config import Provider
from .keys import key_in_use


def verified_path() -> Path:
    env = os.environ.get("QTLESS_AI_VERIFIED")
    return Path(env) if env else Path.home() / ".config" / "qtless" / "ai-verified.json"


def fingerprint(p: Provider) -> str:
    fields = [p.name, p.kind, list(p.models), p.base_url, p.key_env, p.workspace_id]
    if p.kind == "bedrock":  # appended, so the other kinds' fingerprints stay as they were
        fields += [p.region, p.aws_profile]
    entry = json.dumps(fields)
    key = hashlib.sha256(key_in_use(p).encode()).hexdigest()
    return hashlib.sha256(f"{entry}\0{key}".encode()).hexdigest()


def load() -> dict:
    try:
        data = json.loads(verified_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):  # none yet, or unreadable: nothing is verified
        return {}
    return data if isinstance(data, dict) else {}


def is_verified(p: Provider) -> bool:
    rec = load().get(p.name)
    return isinstance(rec, dict) and rec.get("fingerprint") == fingerprint(p)


def record(p: Provider, model: str) -> None:
    """`p` passed Test on `model`."""
    _write({**load(), p.name: {"fingerprint": fingerprint(p), "model": model,
                               "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}})


def forget(name: str) -> None:
    have = load()
    if have.pop(name, None) is not None:
        _write(have)


def _write(data: dict) -> None:
    path = verified_path().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ai-verified.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

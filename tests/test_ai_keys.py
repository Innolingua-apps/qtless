"""Keys typed in AI → Settings: a 0600 file beside ai.toml, read before the environment."""
import json
import os
import stat

import pytest

from qtless.ai import keys
from qtless.ai.config import Config, Provider, key_status
from qtless.ai.providers import ProviderError, for_model

KEY = "sk-ant-stored-SENTINEL-0123456789"
ANT = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR",
       "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_IDENTITY_TOKEN")


@pytest.fixture
def keyfile(tmp_path, monkeypatch):
    f = tmp_path / "cfg" / "ai-keys.json"
    monkeypatch.setenv("QTLESS_AI_KEYS", str(f))
    for v in ANT + ("OPENAI_API_KEY", "LOCAL_KEY"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # no ant profile
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    return f


ANTHROPIC = Provider("anthropic", "anthropic", ("claude-sonnet-5-5",))
LOCAL = Provider("local", "openai", ("local-coder",), base_url="http://127.0.0.1:1/v1", key_env="LOCAL_KEY")
CFG = Config(default="anthropic:claude-sonnet-5-5", providers=(ANTHROPIC, LOCAL))


def test_a_saved_key_is_kept_in_a_file_only_its_owner_reads(keyfile):
    keys.set_key("anthropic", KEY)
    assert keys.stored_key("anthropic") == KEY and json.loads(keyfile.read_text()) == {"anthropic": KEY}
    assert stat.S_IMODE(keyfile.stat().st_mode) == 0o600
    assert stat.S_IMODE(keyfile.parent.stat().st_mode) == 0o700


def test_an_empty_key_clears_it(keyfile):
    keys.set_key("anthropic", KEY)
    keys.set_key("local", "sk-other-0123456789")
    keys.set_key("anthropic", "")
    assert keys.stored_key("anthropic") is None and keys.stored_key("local") == "sk-other-0123456789"
    keys.set_key("anthropic", "")  # clearing one that is not there is fine


def test_no_file_means_no_keys(keyfile):
    assert keys.load_keys() == {} and keys.stored_key("anthropic") is None


def test_a_file_others_can_read_is_refused(keyfile):
    keys.set_key("anthropic", KEY)
    os.chmod(keyfile, 0o644)
    with pytest.raises(keys.KeyStoreError) as e:
        keys.load_keys()
    assert str(e.value).startswith("[config]") and "chmod 600" in str(e.value) and KEY not in str(e.value)
    st = key_status(ANTHROPIC)
    assert not st["found"] and "chmod 600" in st["how"]
    with pytest.raises(ProviderError) as e:
        for_model("anthropic:claude-sonnet-5-5", CFG)
    assert "chmod 600" in str(e.value) and KEY not in str(e.value)


def test_a_file_that_does_not_parse_is_refused_without_its_text(keyfile):
    keyfile.parent.mkdir(mode=0o700)
    keyfile.write_text('{"anthropic": "' + KEY)
    os.chmod(keyfile, 0o600)
    with pytest.raises(keys.KeyStoreError) as e:
        keys.load_keys()
    assert str(e.value).startswith("[config]") and KEY not in str(e.value)


@pytest.mark.parametrize("bad", ["sk ant 123", "sk-ant\n123", "", 12, "x" * 2001])
def test_a_malformed_key_is_refused_without_echoing_it(keyfile, bad):
    if bad == "":
        return  # empty clears, tested above
    with pytest.raises(keys.KeyStoreError) as e:
        keys.set_key("anthropic", bad)
    assert str(e.value).startswith("[settings]") and (not isinstance(bad, str) or bad not in str(e.value))
    assert not keyfile.exists()


def test_the_saved_key_comes_before_the_environment(keyfile, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env-0123456789")
    keys.set_key("anthropic", KEY)
    st = key_status(ANTHROPIC)
    assert st["found"] and st["source"] == "saved in Settings" and KEY not in json.dumps(st)
    assert for_model("anthropic:claude-sonnet-5-5", CFG).client.api_key == KEY


def test_without_a_saved_key_the_environment_still_works(keyfile, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env-0123456789")
    assert key_status(ANTHROPIC)["source"] == "ANTHROPIC_API_KEY"
    assert for_model("anthropic:claude-sonnet-5-5", CFG).client.api_key == "sk-ant-from-env-0123456789"


def test_an_openai_compatible_provider_uses_its_saved_key(keyfile):
    pytest.importorskip("openai")
    with pytest.raises(ProviderError):
        for_model("local:local-coder", CFG)  # LOCAL_KEY unset, nothing saved
    keys.set_key("local", KEY)
    assert key_status(LOCAL)["source"] == "saved in Settings"
    assert for_model("local:local-coder", CFG).client.api_key == KEY

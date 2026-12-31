"""Which providers passed Test with the settings and key they have now."""
import json

import pytest

from qtless.ai import keys, verified
from qtless.ai.config import Provider

P = Provider("local", "openai", ("m1",), base_url="http://127.0.0.1:1/v1", key_env="LOCAL_KEY")


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("LOCAL_KEY", "sk-env-0123456789")


def test_a_recorded_pass_verifies_the_provider():
    assert not verified.is_verified(P)
    verified.record(P, "m1")
    assert verified.is_verified(P) and verified.load()["local"]["model"] == "m1"


@pytest.mark.parametrize("change", [dict(base_url="http://127.0.0.1:2/v1"), dict(models=("m1", "m2")),
                                    dict(kind="anthropic"), dict(key_env="OTHER_KEY")])
def test_changing_the_settings_unverifies(change):
    from dataclasses import replace

    verified.record(P, "m1")
    assert not verified.is_verified(replace(P, **change))


def test_changing_the_key_unverifies(monkeypatch):
    verified.record(P, "m1")
    monkeypatch.setenv("LOCAL_KEY", "sk-env-other-0123456789")
    assert not verified.is_verified(P)
    monkeypatch.setenv("LOCAL_KEY", "sk-env-0123456789")
    keys.set_key("local", "sk-saved-0123456789")  # a saved key now comes first
    assert not verified.is_verified(P)


def test_the_record_holds_no_key():
    keys.set_key("local", "sk-saved-SENTINEL-0123456789")
    verified.record(P, "m1")
    text = verified.verified_path().read_text()
    assert "SENTINEL" not in text and "sk-env" not in text and json.loads(text)["local"]["fingerprint"]


def test_forget_drops_a_provider():
    verified.record(P, "m1")
    verified.forget("local")
    assert not verified.is_verified(P)

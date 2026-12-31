"""Claude on Amazon Bedrock: the bedrock provider kind (Messages API at bedrock-mantle), its
credentials, its Test and its prices. No network: requests go to a stub transport."""
import json
from pathlib import Path

import anyio
import pytest

anthropic = pytest.importorskip("anthropic")
import httpx2 as httpx  # noqa: E402 - the SDK's HTTP client

from qtless.ai import config, keys, probe, providers, settings, spend, verified  # noqa: E402
from qtless.ai.claude import AnthropicProvider  # noqa: E402
from qtless.ai.config import ConfigError, Provider  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "anthropic"
BR = Provider("bedrock", "bedrock", ("anthropic.claude-sonnet-5-5",), region="us-east-1")
AWS_VARS = ("AWS_BEARER_TOKEN_BEDROCK", "ANTHROPIC_AWS_API_KEY", "AWS_PROFILE", "AWS_DEFAULT_PROFILE",
            "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_REGION", "AWS_DEFAULT_REGION",
            "ANTHROPIC_BEDROCK_MANTLE_BASE_URL")


@pytest.fixture(autouse=True)
def _no_aws(tmp_path, monkeypatch):
    """Nothing from this machine's AWS setup: no variables, no ~/.aws files, no instance metadata."""
    for v in AWS_VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "aws-credentials"))
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")


def _toml(tmp_path, body):
    p = tmp_path / "ai.toml"
    p.write_text(body)
    return config.load_config(p)


def test_a_bedrock_provider_reads_and_writes_with_its_region_and_profile(tmp_path):
    cfg = _toml(tmp_path, 'default = "bedrock:anthropic.claude-sonnet-5-5"\n[[provider]]\nname = "bedrock"\n'
                          'kind = "bedrock"\nmodels = ["anthropic.claude-sonnet-5-5"]\nregion = "eu-west-1"\n'
                          'aws_profile = "work"\n')
    p = cfg.providers[0]
    assert (p.kind, p.region, p.aws_profile) == ("bedrock", "eu-west-1", "work")
    again = tmp_path / "again.toml"
    again.write_text(settings._dump(cfg))
    assert config.load_config(again).providers == cfg.providers


@pytest.mark.parametrize("extra,why", [("", "needs region"), ('region = "us east"\n', "region"),
                                       ('region = "us-east-1"\naws_profile = 3\n', "aws_profile must be a string")])
def test_a_bedrock_provider_needs_a_region(tmp_path, extra, why):
    with pytest.raises(ConfigError, match=why):
        _toml(tmp_path, '[[provider]]\nname = "b"\nkind = "bedrock"\nmodels = ["anthropic.claude-sonnet-5-5"]\n' + extra)


def test_region_and_profile_belong_to_bedrock_only(tmp_path):
    with pytest.raises(ConfigError, match="region"):
        _toml(tmp_path, '[[provider]]\nname = "a"\nkind = "anthropic"\nmodels = ["claude-sonnet-5-5"]\nregion = "us-east-1"\n')


def test_a_saved_bedrock_api_key_goes_to_bedrock_mantle_as_a_bearer_key():
    keys.set_key("bedrock", "br-test-token")
    p = providers.make(BR)
    assert isinstance(p, AnthropicProvider)
    c = p.client
    assert type(c).__name__ == "AsyncAnthropicBedrockMantle"
    assert str(c.base_url).rstrip("/") == "https://bedrock-mantle.us-east-1.api.aws/anthropic"
    assert c.api_key == "br-test-token" and not c._use_sigv4


def test_without_a_saved_key_the_variable_then_the_profile_is_used(monkeypatch):
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "from-env")
    assert providers.make(BR).client.api_key == "from-env"
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK")
    c = providers.make(Provider("bedrock", "bedrock", BR.models, region="us-west-2", aws_profile="work")).client
    assert c._use_sigv4 and c.aws_profile == "work" and c.api_key is None
    assert str(c.base_url).startswith("https://bedrock-mantle.us-west-2.api.aws")


def test_key_status_names_where_bedrock_credentials_come_from(monkeypatch):
    st = config.key_status(BR)
    assert not st["found"] and "Bedrock API key" in st["how"] and "AWS_BEARER_TOKEN_BEDROCK" in st["how"]
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "x")
    assert config.key_status(BR)["source"] == "AWS_BEARER_TOKEN_BEDROCK"
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK")
    prof = Provider("bedrock", "bedrock", BR.models, region="us-east-1", aws_profile="work")
    assert config.key_status(prof) == {**config.key_status(prof), "found": True, "source": "AWS profile work"}
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")
    assert config.key_status(BR)["source"] == "AWS credentials"
    keys.set_key("bedrock", "saved")
    assert config.key_status(BR)["source"] == "saved in Settings"


def test_test_is_redone_when_the_region_or_profile_changes():
    a = verified.fingerprint(BR)
    assert verified.fingerprint(Provider("bedrock", "bedrock", BR.models, region="us-west-2")) != a
    assert verified.fingerprint(Provider("bedrock", "bedrock", BR.models, region="us-east-1", aws_profile="p")) != a


def test_an_anthropic_providers_fingerprint_is_unchanged():
    """A provider that passed Test before Bedrock existed stays verified."""
    import hashlib

    p = Provider("anthropic", "anthropic", ("claude-sonnet-5-5",), workspace_id="w")
    entry = json.dumps([p.name, p.kind, list(p.models), p.base_url, p.key_env, p.workspace_id])
    key = hashlib.sha256(keys.key_in_use(p).encode()).hexdigest()
    assert verified.fingerprint(p) == hashlib.sha256(f"{entry}\0{key}".encode()).hexdigest()


def test_bedrock_model_ids_cost_what_the_same_model_costs():
    u = {"input_tokens": 1000, "output_tokens": 500, "cache_read_tokens": 100, "cache_write_tokens": 10}
    assert spend.price("anthropic.claude-sonnet-5-5", u) == spend.price("claude-sonnet-5-5", u) is not None


def _bedrock_provider(handler, seen):
    client = anthropic.AnthropicBedrockMantle  # noqa: F841 - the sync class exists too
    c = anthropic.AsyncAnthropicBedrockMantle(api_key="t", aws_region="us-east-1", max_retries=0,
                                               http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return AnthropicProvider(c, where="Amazon Bedrock", how=keys.BEDROCK_HOW)


def test_test_on_bedrock_skips_the_model_list_and_proves_the_connection_with_the_turn():
    seen = []

    def handler(req):
        seen.append(req.url.path)
        text = (FIX / "tool_call.sse").read_text().replace('"name":"info"', '"name":"ping"').replace('"name":"run"', '"name":"ping"')
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=text)

    out = anyio.run(lambda: probe.run_test(BR, provider=_bedrock_provider(handler, seen)))
    assert out["ok"], out
    assert [s["step"] for s in out["steps"]] == ["reach", "tools"] and "does not list" in out["steps"][0]["detail"]
    assert seen == ["/anthropic/v1/messages"]


def test_a_refused_bedrock_key_says_how_to_set_bedrock_credentials():
    def handler(req):
        return httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "bad"}})

    async def go():
        return [e async for e in _bedrock_provider(handler, []).stream("S", [{"role": "user", "content": [
            {"type": "text", "text": "hi"}]}], [], providers.Settings(model="anthropic.claude-sonnet-5-5"))]
    ev = anyio.run(go)[-1]
    assert ev["type"] == "error" and ev["message"].startswith("[no_key] Amazon Bedrock did not accept the key")
    assert "AWS_BEARER_TOKEN_BEDROCK" in ev["message"] and "ANTHROPIC_API_KEY" not in ev["message"]


def test_missing_aws_credentials_for_a_profile_are_a_no_key_error_not_a_crash():
    """SigV4 resolves credentials while signing; a profile that does not exist must not crash the turn."""
    pytest.importorskip("boto3")
    p = providers.make(Provider("bedrock", "bedrock", BR.models, region="us-east-1", aws_profile="nope"))

    async def go():
        return [e async for e in p.stream("S", [{"role": "user", "content": [{"type": "text", "text": "hi"}]}], [],
                                          providers.Settings(model="anthropic.claude-sonnet-5-5"))]
    ev = anyio.run(go)[-1]
    assert ev["type"] == "error" and ev["message"].startswith("[no_key]"), ev
    assert "nope" in ev["message"]


def test_fetch_models_on_bedrock_offers_claudes_bedrock_ids():
    out = anyio.run(lambda: probe.run_test(BR, provider=_bedrock_provider(lambda r: httpx.Response(500), []),
                                           fetch_only=True))
    assert out["ok"] and out["models"] == list(config.BEDROCK_MODELS)


def test_the_settings_view_shows_region_and_profile_and_needs_boto3_only_to_sign(monkeypatch):
    pytest.importorskip("boto3")
    import importlib.util

    from qtless.web_routes import ai as ai_routes

    v = ai_routes._usable(Provider("b", "bedrock", BR.models, region="us-east-1", aws_profile="work"))
    assert v["usable"]
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda n, *a: None if n == "boto3" else real(n, *a))
    v = ai_routes._usable(Provider("b", "bedrock", BR.models, region="us-east-1", aws_profile="work"))
    assert not v["usable"] and "ai-bedrock" in v["why"]
    keys.set_key("b", "token")
    assert ai_routes._usable(Provider("b", "bedrock", BR.models, region="us-east-1"))["usable"]

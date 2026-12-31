"""The whole of ai.toml: default model, effort, budget, providers, prices."""
import pytest

from qtless.ai.config import (
    DEFAULT_PROVIDERS,
    Config,
    ConfigError,
    Provider,
    load_config,
)

SPEC = '''
default = "anthropic:claude-sonnet-5-5"
effort = "medium"

[budget]
daily = 5.00
monthly = 100.00

[[provider]]
name = "anthropic"
kind = "anthropic"
models = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]

[[provider]]
name = "local"
kind = "openai"
base_url = "http://127.0.0.1:8080/v1"
key_env = ""
models = ["local-coder"]

[prices]
"local-coder" = {input = 0, output = 0}
'''


def _load(tmp_path, text):
    f = tmp_path / "ai.toml"
    f.write_text(text)
    return load_config(f)


def test_no_file_gives_the_defaults(tmp_path):
    cfg = load_config(tmp_path / "ai.toml")
    assert cfg.default == "anthropic:claude-sonnet-5-5" and cfg.effort == "medium"
    assert cfg.providers == DEFAULT_PROVIDERS and [p.name for p in cfg.providers] == ["anthropic"]
    assert cfg.model_for(None) == (DEFAULT_PROVIDERS[0], "claude-sonnet-5-5")


def test_the_spec_example_is_read(tmp_path):
    cfg = _load(tmp_path, SPEC)
    assert (cfg.daily, cfg.monthly, cfg.effort) == (5.0, 100.0, "medium")
    local = cfg.providers[1]
    assert local == Provider("local", "openai", ("local-coder",), base_url="http://127.0.0.1:8080/v1", key_env="")
    assert cfg.prices == {"local-coder": {"input": 0.0, "output": 0.0}}
    assert cfg.model_for("local-coder") == (local, "local-coder")
    assert cfg.model_for("local:local-coder") == (local, "local-coder")
    assert cfg.model_for("opus")[1] == "claude-opus-5-5"


def test_a_default_without_a_provider_part_and_an_i128_style_config(tmp_path):
    cfg = _load(tmp_path, 'default = "claude-haiku-5-5"\neffort = "high"\n')
    assert cfg.model_for(None)[1] == "claude-haiku-5-5" and cfg.effort == "high"
    assert Config(5.0, 100.5, {}).daily == 5.0  # the older positional form still means the same


def test_a_workspace_id_is_kept(tmp_path):
    cfg = _load(tmp_path, '[[provider]]\nname = "anthropic"\nkind = "anthropic"\n'
                          'models = ["claude-sonnet-5-5"]\nworkspace_id = "wrkspc_01"\n')
    assert cfg.providers[0].workspace_id == "wrkspc_01"


@pytest.mark.parametrize("text, said", [
    ('[[provider]]\nname = "x"\nkind = "gemini"\nmodels = ["m"]\n', "kind"),
    ('[[provider]]\nname = "cli"\nkind = "claude-cli"\n', "claude-cli"),
    ('[[provider]]\nname = "x"\nkind = "anthropic"\n', "models"),
    ('[[provider]]\nname = "x"\nkind = "openai"\nmodels = ["m"]\n', "base_url"),
    ('[[provider]]\nname = "x"\nkind = "anthropic"\nmodels = ["m"]\napi_key = "s"\n', "api_key"),
    ('[[provider]]\nname = "a"\nkind = "anthropic"\nmodels = ["m"]\n'
     '[[provider]]\nname = "a"\nkind = "anthropic"\nmodels = ["n"]\n', "twice"),
    ('effort = "turbo"\n', "effort"),
    ('default = "gpt-x"\n', "gpt-x"),
    ('provider = 3\n', "provider"),
])
def test_a_bad_file_is_refused(tmp_path, text, said):
    with pytest.raises(ConfigError, match=r"^\[config\] .*" + said):
        _load(tmp_path, text)


def test_a_model_no_provider_lists(tmp_path):
    with pytest.raises(ConfigError, match=r"^\[unknown_model\] .*gpt-x"):
        load_config(tmp_path / "ai.toml").model_for("gpt-x")


SECRET = "sk-ant-test-SENTINEL-0123456789"


@pytest.fixture
def no_keys(tmp_path, monkeypatch):
    for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR",
              "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_IDENTITY_TOKEN", "LOCAL_KEY"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))


def test_an_anthropic_key_in_the_environment_is_found_by_name_only(no_keys, monkeypatch):
    from qtless.ai.config import key_status

    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    st = key_status(DEFAULT_PROVIDERS[0])
    assert st == {"found": True, "source": "ANTHROPIC_API_KEY", "how": st["how"]} and SECRET not in repr(st)


def test_no_anthropic_key_says_how_to_set_one(no_keys):
    from qtless.ai.config import key_status

    st = key_status(DEFAULT_PROVIDERS[0])
    assert not st["found"] and st["source"] is None and "ANTHROPIC_API_KEY" in st["how"]


def test_an_openai_provider_key_comes_from_its_key_env(no_keys, monkeypatch):
    from qtless.ai.config import key_status

    none = Provider("local", "openai", ("m",), base_url="http://x/v1", key_env="")
    assert key_status(none)["found"] and key_status(none)["source"] == "none needed"
    named = Provider("or", "openai", ("m",), base_url="http://x/v1", key_env="LOCAL_KEY")
    assert not key_status(named)["found"] and "LOCAL_KEY" in key_status(named)["how"]
    monkeypatch.setenv("LOCAL_KEY", SECRET)
    st = key_status(named)
    assert st["found"] and st["source"] == "LOCAL_KEY" and SECRET not in repr(st)


def test_for_model_follows_ai_toml(tmp_path):
    from qtless.ai import providers

    cfg = _load(tmp_path, SPEC + '[[provider]]\nname = "work"\nkind = "anthropic"\nmodels = ["claude-fable-5-1"]\n'
                                  'workspace_id = "wrkspc_01"\n')
    local = providers.for_model("local-coder", cfg)  # an OpenAI-compatible server
    assert local.name == "openai" and str(local.client.base_url).startswith("http://127.0.0.1:8080/v1")
    with pytest.raises(providers.ProviderError, match=r"^\[unknown_model\]"):
        providers.for_model("gpt-x", cfg)
    p = providers.for_model("claude-fable-5-1", cfg)
    assert p.client.default_headers["anthropic-workspace-id"] == "wrkspc_01"
    assert "anthropic-workspace-id" not in providers.for_model("sonnet", cfg).client.default_headers


def test_a_save_keeps_providers_and_prices_and_backs_up_the_old_file(tmp_path):
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text("# mine\n" + SPEC)
    cfg = save_settings({"default": "opus", "effort": "high", "daily": 7, "monthly": None}, f)
    assert (tmp_path / "ai.toml.bak").read_text() == "# mine\n" + SPEC
    again = load_config(f)
    assert again == cfg
    assert (again.default, again.effort, again.daily, again.monthly) == ("opus", "high", 7.0, None)
    assert again.prices == {"local-coder": {"input": 0.0, "output": 0.0}} and len(again.providers) == 2


def test_a_save_with_no_file_writes_only_what_was_set(tmp_path):
    from qtless.ai.settings import save_settings

    f = tmp_path / "sub" / "ai.toml"
    save_settings({"daily": 2.5}, f)
    assert load_config(f) == Config(daily=2.5) and not (tmp_path / "sub" / "ai.toml.bak").exists()
    assert "provider" not in f.read_text()


@pytest.mark.parametrize("updates, said", [
    ({"default": "gpt-x"}, "gpt-x"), ({"effort": "turbo"}, "effort"), ({"daily": -1}, "daily"),
    ({"monthly": "lots"}, "monthly"), ({"api_key": "s"}, "api_key"), ({"provider": []}, "provider"),
    ({"daily": True}, "daily"),
])
def test_a_bad_save_changes_nothing(tmp_path, updates, said):
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text(SPEC)
    with pytest.raises(ConfigError, match=r"^\[settings\] .*" + said):
        save_settings(updates, f)
    assert f.read_text() == SPEC and not (tmp_path / "ai.toml.bak").exists()


def test_a_save_over_a_file_that_does_not_parse_is_refused(tmp_path):
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text("[budget\n")
    with pytest.raises(ConfigError, match=r"^\[config\] "):
        save_settings({"effort": "low"}, f)
    assert f.read_text() == "[budget\n"


def test_the_backup_keeps_the_hand_written_file_across_saves(tmp_path):
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text("# mine\n" + SPEC)
    save_settings({"effort": "high"}, f)
    save_settings({"effort": "low"}, f)
    assert (tmp_path / "ai.toml.bak").read_text() == "# mine\n" + SPEC
    f.write_text("# edited again by hand\n" + SPEC)
    save_settings({"effort": "max"}, f)
    assert (tmp_path / "ai.toml.bak").read_text() == "# edited again by hand\n" + SPEC


def test_a_save_writes_through_a_symlink(tmp_path):
    from qtless.ai.settings import save_settings

    real = tmp_path / "dotfiles" / "ai.toml"
    real.parent.mkdir()
    real.write_text(SPEC)
    link = tmp_path / "ai.toml"
    link.symlink_to(real)
    save_settings({"effort": "high"}, link)
    assert link.is_symlink() and load_config(real).effort == "high"


def test_a_context_window_is_read_checked_and_written_back(tmp_path):
    from qtless.ai.settings import save_settings

    head = '[[provider]]\nname = "local"\nkind = "openai"\nmodels = ["m"]\nbase_url = "http://x/v1"\nkey_env = ""\n'
    f = tmp_path / "ai.toml"
    f.write_text(head + "context = 65536\n")
    assert load_config(f).providers[0].context == 65536
    save_settings({"effort": "low"}, f)
    assert "context = 65536" in f.read_text() and load_config(f).providers[0].context == 65536
    for bad in ("500", '"big"', "true"):
        with pytest.raises(ConfigError, match="context must be a whole number of tokens"):
            _load(tmp_path, head + f"context = {bad}\n")


def test_a_delete_character_in_a_name_is_written_escaped(tmp_path):
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text('[[provider]]\nname = "local"\nkind = "openai"\nmodels = ["m\\u007f"]\nbase_url = "http://x/v1"\n'
                 'key_env = ""\n')
    assert load_config(f).providers[0].models == ("m\x7f",)
    save_settings({"effort": "low"}, f)
    assert load_config(f).providers[0].models == ("m\x7f",) and load_config(f).effort == "low"


def test_a_read_back_failure_is_a_settings_error_without_the_temp_file(tmp_path, monkeypatch):
    from qtless.ai import settings as config

    f = tmp_path / "ai.toml"
    f.write_text('effort = "high"\n')
    monkeypatch.setattr(config, "_dump", lambda cfg: "effort = [\n")
    with pytest.raises(ConfigError) as e:
        config.save_settings({"effort": "low"}, f)
    assert str(e.value).startswith("[settings]") and ".ai.toml." not in str(e.value)
    assert f.read_text() == 'effort = "high"\n'


def test_a_pasted_key_is_not_echoed_in_a_settings_error(tmp_path):
    from qtless.ai.settings import save_settings

    key = "sk-ant-api03-" + "y" * 40
    for updates in ({"effort": key}, {"default": key}):
        with pytest.raises(ConfigError) as e:
            save_settings(updates, tmp_path / "ai.toml")
        assert "sk-ant" not in str(e.value) and "looks like an API key" in str(e.value)


def test_a_hand_edit_during_a_save_is_kept(tmp_path, monkeypatch):
    import tempfile as tf

    from qtless.ai import settings as config

    f = tmp_path / "ai.toml"
    f.write_text('effort = "high"\n')
    real = tf.mkstemp

    def edit_meanwhile(*a, **k):
        f.write_text('effort = "max"\n')  # the person saves the file by hand just now
        return real(*a, **k)

    monkeypatch.setattr(config.tempfile, "mkstemp", edit_meanwhile)
    with pytest.raises(ConfigError, match=r"^\[settings\] ai.toml changed"):
        config.save_settings({"effort": "low"}, f)
    assert f.read_text() == 'effort = "max"\n'


# -- providers edited in AI → Settings ------------------------------------------------------
PRESETS = [
    {"name": "anthropic", "kind": "anthropic", "models": ["claude-sonnet-5-5", "claude-opus-5-5"]},
    {"name": "openai", "kind": "openai", "base_url": "https://api.openai.com/v1", "models": ["gpt-5.1"]},
    {"name": "ollama", "kind": "openai", "base_url": "http://localhost:11434/v1", "key_env": "",
     "models": ["qwen3-coder:30b"]},
]


def test_each_preset_saves_and_reads_back_the_same(tmp_path):
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    cfg = save_settings({"providers": PRESETS, "default": "ollama:qwen3-coder:30b"}, f)
    again = load_config(f)
    assert again == cfg and [p.name for p in again.providers] == ["anthropic", "openai", "ollama"]
    assert again.providers[2].key_env == "" and again.providers[1].base_url == "https://api.openai.com/v1"
    assert again.model_for(None) == (again.providers[2], "qwen3-coder:30b")


def test_a_providers_save_keeps_the_prices(tmp_path):
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text(SPEC)
    save_settings({"providers": PRESETS[:1] + PRESETS[2:], "default": "anthropic:claude-sonnet-5-5"}, f)
    assert load_config(f).prices == {"local-coder": {"input": 0.0, "output": 0.0}}


@pytest.mark.parametrize("entry, said", [
    ({"name": "x", "kind": "bedrock", "models": ["m"]}, "kind"),
    ({"name": "x", "kind": "openai", "base_url": "http://h/v1", "models": []}, "models"),
    ({"name": "x", "kind": "openai", "models": ["m"]}, "base_url"),
    ({"name": "a:b", "kind": "anthropic", "models": ["m"]}, "name"),
    ({"name": "x", "kind": "openai", "base_url": "http://user:pw@h/v1", "models": ["m"]}, "base_url"),
    ({"name": "x", "kind": "anthropic", "models": ["m"], "api_key": "sk-ant-pasted-SENTINEL-0123456789"}, "api_key"),
    ({"name": "x", "kind": "anthropic", "models": ["m"], "context": 10}, "context"),
    ("anthropic", "provider"),
])
def test_a_bad_provider_names_the_field_and_saves_nothing(tmp_path, entry, said):
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text(SPEC)
    with pytest.raises(ConfigError, match=r"^\[settings\] .*" + said) as e:
        save_settings({"providers": [entry], "default": "x:m"}, f)
    assert f.read_text() == SPEC and "SENTINEL" not in str(e.value) and "pw@" not in str(e.value)


def test_two_providers_with_one_name_are_refused(tmp_path):
    from qtless.ai.settings import save_settings

    with pytest.raises(ConfigError, match=r"^\[settings\] .*named twice"):
        save_settings({"providers": [PRESETS[0], PRESETS[0]]}, tmp_path / "ai.toml")


def test_removing_the_default_s_provider_needs_a_new_default(tmp_path):
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text(SPEC)  # default anthropic:claude-sonnet-5-5
    with pytest.raises(ConfigError, match=r"^\[settings\] default"):
        save_settings({"providers": PRESETS[2:]}, f)
    assert save_settings({"providers": PRESETS[2:], "default": "ollama:qwen3-coder:30b"}, f).default_model == "qwen3-coder:30b"


def test_renaming_a_provider_moves_its_key_and_its_default(tmp_path):
    from qtless.ai import keys, verified
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text(SPEC)
    keys.set_key("anthropic", "sk-ant-saved-0123456789")
    verified.record(load_config(f).providers[0], "claude-sonnet-5-5")
    entry = {**PRESETS[0], "name": "claude", "was": "anthropic", "models": list(load_config(f).providers[0].models)}
    cfg = save_settings({"providers": [entry]}, f)
    assert cfg.default == "claude:claude-sonnet-5-5" and keys.stored_key("claude") == "sk-ant-saved-0123456789"
    assert keys.stored_key("anthropic") is None and "anthropic" not in verified.load()


def test_removing_a_provider_drops_its_key_and_its_test(tmp_path):
    from qtless.ai import keys, verified
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text(SPEC)
    keys.set_key("local", "sk-local-0123456789")
    verified.record(load_config(f).providers[1], "local-coder")
    anth = {"name": "anthropic", "kind": "anthropic", "was": "anthropic", "models": list(load_config(f).providers[0].models)}
    save_settings({"providers": [anth]}, f)
    assert keys.stored_key("local") is None and "local" not in verified.load()


def test_an_unchanged_base_url_with_credentials_written_by_hand_is_kept(tmp_path):
    from qtless.ai.settings import save_settings

    f = tmp_path / "ai.toml"
    f.write_text('[[provider]]\nname = "local"\nkind = "openai"\nbase_url = "http://u:pw@h:1/v1"\nmodels = ["m"]\n')
    save_settings({"providers": [{"name": "local", "kind": "openai", "was": "local", "base_url": "http://h:1/v1",
                                  "models": ["m", "n"]}]}, f)
    p = load_config(f).providers[0]
    assert p.base_url == "http://u:pw@h:1/v1" and p.models == ("m", "n")


def test_one_default_model():
    from qtless.ai.providers import Settings

    assert Settings().model == Config().default_model
    assert not hasattr(__import__("qtless.ai.providers", fromlist=["x"]), "DEFAULT_MODEL")

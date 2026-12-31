"""The neutral side of the AI connection.

Messages: [{"role": "user" | "assistant", "content": [block, ...]}] with blocks
  {"type": "text", "text"}
  {"type": "tool_use", "id", "name", "input"}                               (assistant)
  {"type": "tool_result", "tool_use_id", "content": str, "is_error": bool}  (user)
  and any other block a provider returned (Claude's "thinking"), kept and passed back unchanged.
Tools: [{"name", "description", "input_schema"}] (JSON Schema).

Provider.stream(system, messages, tools, settings) is an async iterator of events:
  {"type": "text_delta", "text"}     words as they stream
  {"type": "thinking", "text"}       the model's reasoning summary, as it streams
  {"type": "message", "content"}     the whole assistant message, for the transcript; its
                                     tool_use blocks are the tool calls (a provider runs no tool)
  {"type": "usage", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"}
                                     the call's tokens so far: a later one replaces an earlier
                                     one, so a stopped call still counts what it was billed
  {"type": "stop", "reason", "category"}   reason: end_turn, tool_use, refusal, max_tokens, ...
  {"type": "error", "message"}       the call failed ("[code] message\\nNext: ..."); nothing follows
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol

ALIASES = {"sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5", "haiku": "claude-haiku-5-5"}


def _default_model() -> str:
    from .config import Config  # config.Config.default is the one default

    return Config().default_model


@dataclass(frozen=True)
class Settings:
    model: str = field(default_factory=lambda: _default_model())
    effort: str = "medium"
    max_tokens: int = 64000


class Provider(Protocol):
    name: str

    def stream(self, system: str, messages: list[dict], tools: list[dict],
               settings: Settings) -> AsyncIterator[dict]: ...


class ProviderError(Exception):
    """No provider can serve the model: "[code] message\\nNext: what to do"."""



def for_model(model: str | None, cfg=None) -> Provider:
    """The provider ai.toml (`cfg`, else the file) lists for `model`."""
    from .config import ConfigError, load_config  # config imports this module

    try:
        p, model = (cfg or load_config()).model_for(model)
    except ConfigError as e:
        raise ProviderError(str(e)) from e
    return make(p)


def make(p, key: str | None = None) -> Provider:
    """The provider for ai.toml's entry `p`, with `key`, else its key (saved in Settings, else
    the environment); "[no_key] …" and the like as ProviderError."""
    from .keys import KeyStoreError, stored_key

    try:
        saved = key or stored_key(p.name)
    except KeyStoreError as e:
        raise ProviderError(str(e)) from e
    if p.kind == "openai":
        return _openai(p, saved)
    if p.kind == "bedrock":
        return _bedrock(p, saved)
    try:
        from .claude import AnthropicProvider
    except ImportError as e:
        raise ProviderError("[no_provider] the anthropic package is not installed\n"
                            "Next: uv sync --extra ai (with the extras you already use; pip: pip install 'qtless[ai]')") from e
    return AnthropicProvider(workspace_id=p.workspace_id, api_key=saved)


def _openai(p, saved: str | None = None) -> Provider:
    """An OpenAI-compatible provider; its key is the one saved in Settings, else the variable
    key_env names (OPENAI_API_KEY when unset, none when empty)."""
    import os

    from .keys import key_var

    try:
        from .openai_compat import OpenAICompatProvider
    except ImportError as e:
        raise ProviderError("[no_provider] the openai package is not installed\n"
                            "Next: uv sync --extra ai-openai  (pip: pip install 'qtless[ai-openai]')") from e
    var = key_var(p)
    key = saved or (os.environ.get(var) if var else None)
    if var and not key:
        raise ProviderError(f"[no_key] {p.name} needs a key in {var}\n"
                            f"Next: save a key in AI → Settings, or set {var} in qtless-server's environment "
                            "and restart qtless-server")
    return OpenAICompatProvider(base_url=p.base_url, api_key=key)


def _bedrock(p, saved: str | None = None) -> Provider:
    """Claude on Amazon Bedrock (the Messages API at bedrock-mantle.<region>.api.aws): a Bedrock
    API key (saved in Settings, else the variable key_env names), else AWS credentials signing each
    request (the provider's aws_profile, else the default chain: AWS_PROFILE, the AWS_* variables,
    ~/.aws, an instance role)."""
    import os

    from .keys import BEDROCK_HOW, bedrock_var

    try:
        import anthropic

        from .claude import AnthropicProvider
    except ImportError as e:
        raise ProviderError("[no_provider] the anthropic package is not installed\n"
                            "Next: uv sync --extra ai-bedrock  (pip: pip install 'qtless[ai-bedrock]')") from e
    var = bedrock_var(p)
    key = saved or (os.environ.get(var) if var else None)
    auth = {"api_key": key} if key else {"aws_profile": p.aws_profile} if p.aws_profile else {}
    try:
        client = anthropic.AsyncAnthropicBedrockMantle(aws_region=p.region, **auth)
    except anthropic.AnthropicError as e:
        raise ProviderError(f"[no_key] Amazon Bedrock: {e}\nNext: {BEDROCK_HOW}") from e
    return AnthropicProvider(client, where="Amazon Bedrock", how=BEDROCK_HOW)

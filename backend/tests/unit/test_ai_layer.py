"""Unit tests for LLM router response parsing, profiles and tool registry."""

import pytest

from app.ai.llm_router import LLMResponse
from app.ai.profiles import (
    DEFAULT_PROFILE,
    REGISTRY,
    UnknownProfileError,
    list_profiles,
    resolve_profile,
)
from app.ai.tool_registry import get_tool, list_tools


class TestLLMResponseJson:
    def test_plain_json(self) -> None:
        response = LLMResponse(text='{"steps": []}', provider="openai", model="m")
        assert response.try_parse_json() == {"steps": []}

    def test_fenced_json(self) -> None:
        response = LLMResponse(text='```json\n{"a": 1}\n```', provider="openai", model="m")
        assert response.try_parse_json() == {"a": 1}

    def test_json_wrapped_in_prose(self) -> None:
        response = LLMResponse(
            text='Plan: {"steps": [{"tool": "x"}]} — listo', provider="openai", model="m"
        )
        assert response.try_parse_json() == {"steps": [{"tool": "x"}]}

    def test_no_json_returns_none(self) -> None:
        response = LLMResponse(text="no structured output here", provider="openai", model="m")
        assert response.try_parse_json() is None

    def test_non_dict_json_returns_none(self) -> None:
        response = LLMResponse(text="[1, 2, 3]", provider="openai", model="m")
        assert response.try_parse_json() is None


class TestProfiles:
    def test_default_profile(self) -> None:
        assert resolve_profile().name == DEFAULT_PROFILE
        assert DEFAULT_PROFILE in REGISTRY

    def test_by_name(self) -> None:
        profile = resolve_profile("claude-sonnet")
        assert profile.provider == "anthropic"

    def test_unknown_raises(self) -> None:
        with pytest.raises(UnknownProfileError):
            resolve_profile("does-not-exist")

    def test_custom_provider_model(self) -> None:
        profile = resolve_profile(provider="gemini", model="gemini-x")
        assert profile.provider == "gemini"
        assert profile.model == "gemini-x"

    def test_list_profiles_exposes_registry(self) -> None:
        names = {profile["name"] for profile in list_profiles()}
        assert names == set(REGISTRY)


class TestToolRegistry:
    def test_builtin_tools_registered(self) -> None:
        names = {tool["name"] for tool in list_tools()}
        assert {"http_request", "linear_create_issue", "slack_post_message", "notify_user"} <= names

    def test_approval_flags(self) -> None:
        assert get_tool("http_request").requires_approval is True
        assert get_tool("notify_user").requires_approval is False

    def test_validate_args(self) -> None:
        spec = get_tool("http_request")
        assert spec.validate_args({"method": "GET", "url": "https://x"}) == []
        assert "missing required argument 'url'" in spec.validate_args({"method": "GET"})[0]
        assert any("unknown argument" in e for e in spec.validate_args({"method": "GET", "url": "u", "zzz": 1}))

    def test_unknown_tool_raises(self) -> None:
        with pytest.raises(KeyError):
            get_tool("nope")

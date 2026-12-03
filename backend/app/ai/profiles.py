"""LLM profile registry — curated provider/model presets.

A profile bundles everything needed to call one model: provider id, model
name and generation defaults. Organizations pick a profile by name in their
settings; ``resolve_profile`` falls back to a safe default.
"""

from dataclasses import asdict, dataclass


@dataclass(frozen=True, slots=True)
class LLMProfile:
    name: str
    provider: str  # gemini | openai | anthropic | ollama
    model: str
    temperature: float = 0.2
    max_output_tokens: int = 2048
    supports_tools: bool = True
    supports_json_mode: bool = True

    def to_dict(self) -> dict:
        return asdict(self)


REGISTRY: dict[str, LLMProfile] = {
    profile.name: profile
    for profile in (
        LLMProfile(name="gemini-flash", provider="gemini", model="gemini-2.0-flash"),
        LLMProfile(name="gemini-pro", provider="gemini", model="gemini-2.0-pro", temperature=0.1),
        LLMProfile(name="gpt-4o-mini", provider="openai", model="gpt-4o-mini"),
        LLMProfile(name="gpt-4o", provider="openai", model="gpt-4o", temperature=0.1),
        LLMProfile(
            name="claude-haiku",
            provider="anthropic",
            model="claude-3-5-haiku-latest",
            max_output_tokens=4096,
        ),
        LLMProfile(
            name="claude-sonnet",
            provider="anthropic",
            model="claude-3-5-sonnet-latest",
            temperature=0.1,
            max_output_tokens=4096,
        ),
        LLMProfile(
            name="ollama-llama3",
            provider="ollama",
            model="llama3.1:8b",
            supports_tools=False,
        ),
    )
}

DEFAULT_PROFILE = "gpt-4o-mini"


class UnknownProfileError(ValueError):
    pass


def resolve_profile(
    name: str | None = None,
    *,
    provider: str | None = None,
    model: str | None = None,
) -> LLMProfile:
    """Resolve a profile by name or synthesize one from provider+model."""
    if name:
        profile = REGISTRY.get(name)
        if profile is None:
            raise UnknownProfileError(f"Unknown LLM profile {name!r}")
        if provider or model:
            return LLMProfile(
                name=f"{profile.name}-custom",
                provider=provider or profile.provider,
                model=model or profile.model,
                temperature=profile.temperature,
                max_output_tokens=profile.max_output_tokens,
                supports_tools=profile.supports_tools,
                supports_json_mode=profile.supports_json_mode,
            )
        return profile
    if provider and model:
        return LLMProfile(
            name=f"{provider}:{model}",
            provider=provider,
            model=model,
        )
    return REGISTRY[DEFAULT_PROFILE]


def list_profiles() -> list[dict]:
    return [profile.to_dict() for profile in REGISTRY.values()]


__all__ = [
    "DEFAULT_PROFILE",
    "REGISTRY",
    "LLMProfile",
    "UnknownProfileError",
    "list_profiles",
    "resolve_profile",
]

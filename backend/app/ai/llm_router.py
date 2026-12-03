"""Multi-LLM router — one async interface over Gemini/OpenAI/Anthropic/Ollama.

Provider SDKs are imported lazily inside each call so a missing API key
only affects that provider, never the application boot.
"""

import json
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.ai.profiles import LLMProfile
from app.core.config import settings


class LLMError(Exception):
    """Base error for provider failures."""


class LLMNotConfigured(LLMError):
    """Required API key/base URL missing for the selected provider."""


class LLMProviderError(LLMError):
    """The upstream provider returned an error."""


@dataclass(slots=True)
class LLMResponse:
    text: str
    provider: str
    model: str
    usage: dict[str, int] = field(default_factory=dict)
    stop_reason: str | None = None
    json_object: dict[str, Any] | None = None

    def try_parse_json(self) -> dict[str, Any] | None:
        """Best-effort JSON extraction (models often wrap JSON in prose/fences)."""
        if self.json_object is not None:
            return self.json_object
        raw = self.text.strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            raw = raw.removeprefix("json")
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            parsed = json.loads(raw[start : end + 1])
            self.json_object = parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
        return self.json_object


class LLMRouter:
    """Stateless router; instantiate per request or reuse freely."""

    async def complete(
        self,
        profile: LLMProfile,
        *,
        system: str,
        messages: list[dict[str, str]],
        json_mode: bool = False,
    ) -> LLMResponse:
        """Send a chat completion; ``messages`` are {"role","content"} dicts."""
        if profile.provider == "openai":
            return await self._openai(profile, system, messages, json_mode)
        if profile.provider == "anthropic":
            return await self._anthropic(profile, system, messages, json_mode)
        if profile.provider == "gemini":
            return await self._gemini(profile, system, messages, json_mode)
        if profile.provider == "ollama":
            return await self._ollama(profile, system, messages, json_mode)
        raise LLMError(f"Unsupported provider {profile.provider!r}")

    # --- OpenAI -----------------------------------------------------------

    async def _openai(
        self,
        profile: LLMProfile,
        system: str,
        messages: list[dict[str, str]],
        json_mode: bool,
    ) -> LLMResponse:
        if not settings.openai_api_key:
            raise LLMNotConfigured("OPENAI_API_KEY is not set")
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=settings.openai_api_key)
        kwargs: dict[str, Any] = {
            "model": profile.model,
            "temperature": profile.temperature,
            "max_tokens": profile.max_output_tokens,
            "messages": [{"role": "system", "content": system}, *messages],
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            response = await client.chat.completions.create(**kwargs)
        except Exception as exc:
            raise LLMProviderError(f"openai: {exc}") from exc
        choice = response.choices[0]
        usage = getattr(response, "usage", None)
        return LLMResponse(
            text=choice.message.content or "",
            provider="openai",
            model=profile.model,
            usage={
                "input_tokens": getattr(usage, "prompt_tokens", 0) or 0,
                "output_tokens": getattr(usage, "completion_tokens", 0) or 0,
            },
            stop_reason=choice.finish_reason,
        )

    # --- Anthropic --------------------------------------------------------

    async def _anthropic(
        self,
        profile: LLMProfile,
        system: str,
        messages: list[dict[str, str]],
        json_mode: bool,
    ) -> LLMResponse:
        if not settings.anthropic_api_key:
            raise LLMNotConfigured("ANTHROPIC_API_KEY is not set")
        from anthropic import AsyncAnthropic

        client = AsyncAnthropic(api_key=settings.anthropic_api_key)
        content = "\n\n".join(str(m.get("content", "")) for m in messages)
        try:
            response = await client.messages.create(
                model=profile.model,
                system=system + ("\nRespond ONLY with a JSON object." if json_mode else ""),
                messages=[{"role": "user", "content": content}],
                max_tokens=profile.max_output_tokens,
                temperature=profile.temperature,
            )
        except Exception as exc:
            raise LLMProviderError(f"anthropic: {exc}") from exc
        text = "".join(block.text for block in response.content if hasattr(block, "text"))
        return LLMResponse(
            text=text,
            provider="anthropic",
            model=profile.model,
            usage={
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
            },
            stop_reason=response.stop_reason,
        )

    # --- Gemini -----------------------------------------------------------

    async def _gemini(
        self,
        profile: LLMProfile,
        system: str,
        messages: list[dict[str, str]],
        json_mode: bool,
    ) -> LLMResponse:
        if not settings.gemini_api_key:
            raise LLMNotConfigured("GEMINI_API_KEY is not set")
        from google import genai
        from google.genai import types as genai_types

        client = genai.Client(api_key=settings.gemini_api_key)
        prompt = "\n\n".join(str(m.get("content", "")) for m in messages)
        config = genai_types.GenerateContentConfig(
            system_instruction=system,
            temperature=profile.temperature,
            max_output_tokens=profile.max_output_tokens,
            response_mime_type="application/json" if json_mode else None,
        )
        try:
            response = await client.aio.models.generate_content(
                model=profile.model,
                contents=prompt,
                config=config,
            )
        except Exception as exc:
            raise LLMProviderError(f"gemini: {exc}") from exc
        usage = getattr(response, "usage_metadata", None)
        return LLMResponse(
            text=response.text or "",
            provider="gemini",
            model=profile.model,
            usage={
                "input_tokens": getattr(usage, "prompt_token_count", 0) or 0,
                "output_tokens": getattr(usage, "candidates_token_count", 0) or 0,
            },
        )

    # --- Ollama -----------------------------------------------------------

    async def _ollama(
        self,
        profile: LLMProfile,
        system: str,
        messages: list[dict[str, str]],
        json_mode: bool,
    ) -> LLMResponse:
        payload = {
            "model": profile.model,
            "stream": False,
            "messages": [{"role": "system", "content": system}, *messages],
            "options": {"temperature": profile.temperature},
        }
        if json_mode:
            payload["format"] = "json"
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{settings.ollama_base_url.rstrip('/')}/api/chat", json=payload
                )
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"ollama: {exc}") from exc
        usage = data.get("usage", {}) or {}
        return LLMResponse(
            text=data.get("message", {}).get("content", ""),
            provider="ollama",
            model=profile.model,
            usage={
                "input_tokens": usage.get("prompt_tokens", 0) or data.get("prompt_eval_count", 0),
                "output_tokens": usage.get("completion_tokens", 0) or data.get("eval_count", 0),
            },
        )


__all__ = [
    "LLMError",
    "LLMNotConfigured",
    "LLMProviderError",
    "LLMResponse",
    "LLMRouter",
]

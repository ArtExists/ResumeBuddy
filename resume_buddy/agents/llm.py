"""Abstract LLM Provider interface with Gemini and Fake/Test implementations."""

from __future__ import annotations

import abc
import logging
import time
from typing import Any, Callable, Optional, Sequence

from resume_buddy.config import LLMConfig

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """Base exception for LLM operations."""
    pass


class LLMAuthError(LLMError):
    """Raised when LLM API authentication fails."""
    pass


class LLMParseError(LLMError):
    """Raised when LLM structured output cannot be parsed into the expected schema."""
    pass


class LLMProvider(abc.ABC):
    """Abstract interface for LLM providers."""

    @abc.abstractmethod
    def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        json_mode: bool = False,
        use_search: bool = False,
    ) -> str:
        """Generate text from the LLM given a prompt and configuration."""
        pass


class GeminiProvider(LLMProvider):
    """Google Gemini LLM implementation using the modern google-genai SDK."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.8-flash",
        max_retries: int = 2,
        retry_delay_seconds: float = 2.0,
    ) -> None:
        if not api_key:
            raise LLMAuthError("GEMINI_API_KEY must be provided for GeminiProvider.")
        self.api_key = api_key
        self.model = model
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                from google import genai
                self._client = genai.Client(api_key=self.api_key)
            except Exception as e:
                raise LLMError(f"Failed to initialize google-genai client: {e}") from e
        return self._client

    def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        json_mode: bool = False,
        use_search: bool = False,
    ) -> str:
        """Call Gemini model with retries and exponential backoff."""
        from google.genai import types

        client = self._get_client()

        # Build tools if search/grounding is enabled
        tools: Optional[list[Any]] = None
        if use_search:
            try:
                tools = [types.Tool(google_search=types.GoogleSearch())]
            except Exception as e:
                logger.warning("Could not attach GoogleSearch tool: %s", e)

        config_args: dict[str, Any] = {}
        if system_instruction:
            config_args["system_instruction"] = system_instruction
        if json_mode:
            config_args["response_mime_type"] = "application/json"
        if tools:
            config_args["tools"] = tools

        gen_config = types.GenerateContentConfig(**config_args) if config_args else None

        last_exception: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 2):
            try:
                logger.info(
                    "Calling Gemini model '%s' (attempt %d/%d)...",
                    self.model,
                    attempt,
                    self.max_retries + 1,
                )
                response = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=gen_config,
                )
                if not response.text:
                    raise LLMError("Gemini returned empty response text.")
                return response.text

            except Exception as e:
                last_exception = e
                err_str = str(e).lower()
                if "api key" in err_str or "unauthenticated" in err_str or "401" in err_str:
                    raise LLMAuthError(f"Gemini API authentication failed: {e}") from e

                # If search grounding failed due to quota/429/plan, fall back without search tool
                if tools and ("quota" in err_str or "resource_exhausted" in err_str or "429" in err_str):
                    logger.warning(
                        "Search grounding quota exceeded or not permitted on current plan. Falling back to direct model knowledge."
                    )
                    tools = None
                    config_args.pop("tools", None)
                    gen_config = types.GenerateContentConfig(**config_args) if config_args else None
                    continue

                logger.warning(
                    "Gemini API call failed on attempt %d: %s",
                    attempt,
                    e,
                )

            if attempt <= self.max_retries:
                time.sleep(self.retry_delay_seconds * (attempt ** 1.5))

        raise LLMError(
            f"Gemini API call failed after {self.max_retries + 1} attempts: {last_exception}"
        ) from last_exception


class FakeLLMProvider(LLMProvider):
    """Deterministic fake LLM provider for unit tests and local simulation."""

    def __init__(
        self,
        responses: Optional[Sequence[str]] = None,
        handler: Optional[Callable[[str], str]] = None,
    ) -> None:
        self.responses: list[str] = list(responses or [])
        self.handler = handler
        self.call_history: list[dict[str, Any]] = []

    def queue_response(self, text: str) -> None:
        """Add a response to the queue."""
        self.responses.append(text)

    def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        json_mode: bool = False,
        use_search: bool = False,
    ) -> str:
        self.call_history.append({
            "prompt": prompt,
            "system_instruction": system_instruction,
            "json_mode": json_mode,
            "use_search": use_search,
        })

        if self.handler:
            return self.handler(prompt)

        if not self.responses:
            raise LLMError("FakeLLMProvider has no responses queued.")

        return self.responses.pop(0)


def get_llm_provider(config: LLMConfig) -> LLMProvider:
    """Factory creating an LLMProvider based on configuration."""
    provider_type = config.provider.strip().lower()
    if provider_type == "gemini":
        return GeminiProvider(
            api_key=config.api_key,
            model=config.model,
            max_retries=config.max_retries,
            retry_delay_seconds=config.retry_delay_seconds,
        )
    elif provider_type in ("fake", "mock"):
        return FakeLLMProvider()
    else:
        raise ValueError(f"Unsupported LLM provider: {config.provider}")

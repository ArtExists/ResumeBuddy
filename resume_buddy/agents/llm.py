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


class LLMRateLimitError(LLMError):
    """Raised when LLM API rate limits or quotas are exceeded."""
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
        model: str = "gemini-2.0-flash",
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

                # Treat permission denied / bad model name as a rate-limit class error so fallback triggers
                if "permission_denied" in err_str or "403" in err_str or "model not found" in err_str or "not found" in err_str:
                    raise LLMRateLimitError(f"Gemini API permission denied or model unavailable: {e}") from e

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

        err_str = str(last_exception).lower()
        if (
            "quota" in err_str
            or "resource_exhausted" in err_str
            or "429" in err_str
            or "permission_denied" in err_str
            or "403" in err_str
            or "not found" in err_str
        ):
            raise LLMRateLimitError(
                f"Gemini API unavailable after {self.max_retries + 1} attempts: {last_exception}"
            ) from last_exception

        raise LLMError(
            f"Gemini API call failed after {self.max_retries + 1} attempts: {last_exception}"
        ) from last_exception


class MistralProvider(LLMProvider):
    """Mistral AI implementation using the official REST API (OpenAI-compatible)."""

    def __init__(
        self,
        api_key: str,
        model: str = "mistral-small-latest",
        max_retries: int = 2,
        retry_delay_seconds: float = 2.0,
        api_base: str = "https://api.mistral.ai/v1",
    ) -> None:
        if not api_key:
            raise LLMAuthError("MISTRAL_API_KEY must be provided for MistralProvider.")
        self.api_key = api_key
        self.model = model
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds
        self.api_base = api_base.rstrip("/")

    def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        json_mode: bool = False,
        use_search: bool = False,
    ) -> str:
        """Call Mistral chat completions with retries and exponential backoff."""
        import httpx

        messages: list[dict[str, str]] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        url = f"{self.api_base}/chat/completions"
        last_exception: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 2):
            try:
                logger.info(
                    "Calling Mistral model '%s' (attempt %d/%d)...",
                    self.model,
                    attempt,
                    self.max_retries + 1,
                )
                with httpx.Client(timeout=45.0) as client:
                    resp = client.post(url, json=payload, headers=headers)

                if resp.status_code in (401, 403):
                    raise LLMAuthError(f"Mistral API authentication failed (HTTP {resp.status_code}): {resp.text}")

                if resp.status_code == 429:
                    raise LLMRateLimitError(f"Mistral API rate limit or quota exceeded (HTTP 429): {resp.text}")

                if resp.status_code >= 400:
                    raise LLMError(f"Mistral API error (HTTP {resp.status_code}): {resp.text}")
                data = resp.json()
                choices = data.get("choices", [])
                if not choices:
                    raise LLMError("Mistral returned empty choices list.")

                content = choices[0].get("message", {}).get("content", "")
                if not content:
                    raise LLMError("Mistral returned empty message content.")
                return content

            except (LLMAuthError, LLMRateLimitError):
                raise
            except Exception as e:
                last_exception = e
                logger.warning("Mistral API call failed on attempt %d: %s", attempt, e)

            if attempt <= self.max_retries:
                time.sleep(self.retry_delay_seconds * (attempt ** 1.5))

        raise LLMError(
            f"Mistral API call failed after {self.max_retries + 1} attempts: {last_exception}"
        ) from last_exception


class FallbackLLMProvider(LLMProvider):
    """Orchestrates a primary provider with an automatic fallback on failure or rate limits."""

    def __init__(
        self,
        primary: LLMProvider,
        fallback: LLMProvider,
        primary_name: str = "Gemini",
        fallback_name: str = "Mistral",
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.primary_name = primary_name
        self.fallback_name = fallback_name

    def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        json_mode: bool = False,
        use_search: bool = False,
    ) -> str:
        try:
            return self.primary.generate(
                prompt=prompt,
                system_instruction=system_instruction,
                json_mode=json_mode,
                use_search=use_search,
            )
        except Exception as primary_error:
            logger.warning(
                "Primary LLM (%s) failed or rate-limited: %s. Automatically falling back to %s...",
                self.primary_name,
                primary_error,
                self.fallback_name,
            )
            try:
                return self.fallback.generate(
                    prompt=prompt,
                    system_instruction=system_instruction,
                    json_mode=json_mode,
                    use_search=False,
                )
            except Exception as fallback_error:
                raise LLMError(
                    f"Both primary ({self.primary_name}: {primary_error}) and fallback ({self.fallback_name}: {fallback_error}) failed."
                ) from fallback_error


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
    """Factory creating an LLMProvider based on configuration, enabling automatic fallback."""
    provider_type = config.provider.strip().lower()

    if provider_type in ("fake", "mock"):
        return FakeLLMProvider()

    gemini_key = config.api_key.strip()
    mistral_key = config.mistral_api_key.strip()

    gemini_inst: Optional[GeminiProvider] = None
    if gemini_key:
        gemini_inst = GeminiProvider(
            api_key=gemini_key,
            model=config.model,
            max_retries=config.max_retries,
            retry_delay_seconds=config.retry_delay_seconds,
        )

    mistral_inst: Optional[MistralProvider] = None
    if mistral_key:
        mistral_inst = MistralProvider(
            api_key=mistral_key,
            model=config.mistral_model or "mistral-small-latest",
            max_retries=config.max_retries,
            retry_delay_seconds=config.retry_delay_seconds,
        )

    if provider_type == "mistral":
        if not mistral_inst:
            raise LLMAuthError("MISTRAL_API_KEY must be provided for Mistral provider.")
        if gemini_inst and config.fallback_provider == "gemini":
            return FallbackLLMProvider(
                primary=mistral_inst,
                fallback=gemini_inst,
                primary_name="Mistral",
                fallback_name="Gemini",
            )
        return mistral_inst

    # If Gemini is primary and Mistral fallback key is available, wrap with FallbackLLMProvider
    if gemini_inst and mistral_inst and config.fallback_provider == "mistral":
        logger.info("Configured Gemini as primary LLM with automatic Mistral fallback on rate limits.")
        return FallbackLLMProvider(
            primary=gemini_inst,
            fallback=mistral_inst,
            primary_name="Gemini",
            fallback_name="Mistral",
        )

    if gemini_inst:
        return gemini_inst

    if mistral_inst:
        logger.info("No Gemini API key provided; using Mistral as primary LLM.")
        return mistral_inst

    if provider_type == "gemini":
        raise LLMAuthError("GEMINI_API_KEY (or MISTRAL_API_KEY fallback) must be provided.")

    raise ValueError(f"Unsupported LLM provider: {config.provider}")


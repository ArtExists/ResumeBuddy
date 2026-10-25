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


class OpenRouterProvider(LLMProvider):
    """OpenRouter.ai implementation — OpenAI-compatible aggregator supporting many free models.

    Recommended free models (as of 2025):
      - openrouter/free           (auto-routes to best available free model — RECOMMENDED)
      - google/gemma-4-31b-it:free
      - nvidia/nemotron-3.5-lightning:free
      - mistralai/mistral-7b-instruct:free
      - meta-llama/llama-3.1-8b-instruct:free
    """

    DEFAULT_MODEL = "openrouter/free"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        max_retries: int = 2,
        retry_delay_seconds: float = 2.0,
        app_name: str = "ResumeBuddy",
    ) -> None:
        if not api_key:
            raise LLMAuthError("OPENROUTER_API_KEY must be provided for OpenRouterProvider.")
        self.api_key = api_key
        self.model = model
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds
        self.app_name = app_name

    def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        json_mode: bool = False,
        use_search: bool = False,
    ) -> str:
        """Call OpenRouter chat completions endpoint with retries."""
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
            "HTTP-Referer": "https://resumebuddy.streamlit.app",
            "X-Title": self.app_name,
        }

        url = "https://openrouter.ai/api/v1/chat/completions"
        last_exception: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 2):
            try:
                logger.info(
                    "Calling OpenRouter model '%s' (attempt %d/%d)...",
                    self.model,
                    attempt,
                    self.max_retries + 1,
                )
                with httpx.Client(timeout=60.0) as client:
                    resp = client.post(url, json=payload, headers=headers)

                if resp.status_code in (401, 403):
                    raise LLMAuthError(f"OpenRouter authentication failed (HTTP {resp.status_code}): {resp.text}")

                if resp.status_code == 429:
                    raise LLMRateLimitError(f"OpenRouter rate limit exceeded (HTTP 429): {resp.text}")

                if resp.status_code >= 400:
                    raise LLMError(f"OpenRouter API error (HTTP {resp.status_code}): {resp.text}")

                data = resp.json()

                # OpenRouter wraps errors inside a 200 response in some cases
                if "error" in data:
                    err = data["error"]
                    code = err.get("code", 0)
                    msg = err.get("message", str(err))
                    if code in (401, 403):
                        raise LLMAuthError(f"OpenRouter authentication error: {msg}")
                    if code == 429:
                        raise LLMRateLimitError(f"OpenRouter rate limit: {msg}")
                    raise LLMError(f"OpenRouter returned error: {msg}")

                choices = data.get("choices", [])
                if not choices:
                    raise LLMError("OpenRouter returned empty choices list.")

                content = choices[0].get("message", {}).get("content", "")
                if not content:
                    raise LLMError("OpenRouter returned empty message content.")
                return content

            except (LLMAuthError, LLMRateLimitError):
                raise
            except Exception as e:
                last_exception = e
                logger.warning("OpenRouter API call failed on attempt %d: %s", attempt, e)

            if attempt <= self.max_retries:
                time.sleep(self.retry_delay_seconds * (attempt ** 1.5))

        raise LLMError(
            f"OpenRouter API call failed after {self.max_retries + 1} attempts: {last_exception}"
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
    """Factory creating an LLMProvider based on configuration, with up to 3-tier fallback.

    Fallback chain (when keys are available): Gemini → OpenRouter → Mistral
    """
    provider_type = config.provider.strip().lower()

    if provider_type in ("fake", "mock"):
        return FakeLLMProvider()

    gemini_key = config.api_key.strip()
    mistral_key = getattr(config, "mistral_api_key", "").strip()
    openrouter_key = getattr(config, "openrouter_api_key", "").strip()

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
            model=getattr(config, "mistral_model", None) or "mistral-small-latest",
            max_retries=config.max_retries,
            retry_delay_seconds=config.retry_delay_seconds,
        )

    openrouter_inst: Optional[OpenRouterProvider] = None
    if openrouter_key:
        openrouter_model = getattr(config, "openrouter_model", None) or OpenRouterProvider.DEFAULT_MODEL
        openrouter_inst = OpenRouterProvider(
            api_key=openrouter_key,
            model=openrouter_model,
            max_retries=config.max_retries,
            retry_delay_seconds=config.retry_delay_seconds,
        )

    # Explicit provider overrides
    if provider_type == "openrouter":
        if not openrouter_inst:
            raise LLMAuthError("OPENROUTER_API_KEY must be provided for OpenRouter provider.")
        return openrouter_inst

    if provider_type == "mistral":
        if not mistral_inst:
            raise LLMAuthError("MISTRAL_API_KEY must be provided for Mistral provider.")
        return mistral_inst

    # Build fallback chain: Gemini → OpenRouter → Mistral
    # Collect available fallbacks in priority order
    fallbacks: list[tuple[LLMProvider, str]] = []
    if openrouter_inst:
        fallbacks.append((openrouter_inst, "OpenRouter"))
    if mistral_inst:
        fallbacks.append((mistral_inst, "Mistral"))

    if gemini_inst and fallbacks:
        # Chain fallbacks: wrap right-to-left so first fallback is tried first
        current_fallback, current_name = fallbacks[-1]
        for fb_provider, fb_name in reversed(fallbacks[:-1]):
            current_fallback = FallbackLLMProvider(
                primary=fb_provider,
                fallback=current_fallback,
                primary_name=fb_name,
                fallback_name=current_name,
            )
            current_name = f"{fb_name}+{current_name}"
        provider = FallbackLLMProvider(
            primary=gemini_inst,
            fallback=current_fallback,
            primary_name="Gemini",
            fallback_name=fallbacks[0][1],
        )
        logger.info(
            "LLM chain: Gemini → %s",
            " → ".join(name for _, name in fallbacks),
        )
        return provider

    if gemini_inst:
        return gemini_inst

    if openrouter_inst:
        logger.info("Using OpenRouter as primary LLM.")
        if mistral_inst:
            return FallbackLLMProvider(
                primary=openrouter_inst,
                fallback=mistral_inst,
                primary_name="OpenRouter",
                fallback_name="Mistral",
            )
        return openrouter_inst

    if mistral_inst:
        logger.info("Using Mistral as primary LLM (no other keys provided).")
        return mistral_inst

    raise LLMAuthError(
        "No API key provided. Please supply at least one of: "
        "GEMINI_API_KEY, OPENROUTER_API_KEY, or MISTRAL_API_KEY."
    )


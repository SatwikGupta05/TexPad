"""Cloud and local AI provider adapters built on a unified interface."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from .base import (
    AIAuthError,
    AIExplanationResult,
    AIProviderAdapter,
    AIProviderError,
    AIRateLimitError,
    AITimeoutError,
    AIUnavailableError,
    KeyVerificationResult,
)
from .context import TrimmedErrorContext
from .validation import TunnelURLValidationError, validate_tunnel_url


_CODE_BLOCK_RE = re.compile(r"```(?:latex|tex)?\s*\n([\s\S]*?)```", re.IGNORECASE)


def _build_prompts(context: TrimmedErrorContext) -> tuple[str, str]:
    system_prompt = (
        "You are a concise LaTeX debugging assistant. Explain the compile error "
        "clearly in 1-3 sentences and provide the corrected LaTeX lines. "
        'Reply in JSON with keys "explanation" and "suggested_fix".'
    )
    user_prompt = (
        f"Compile error:\n{context.trimmed_error}\n\n"
        f"Relevant LaTeX section (with line numbers):\n{context.section_excerpt}"
    )
    return system_prompt, user_prompt


def _parse_model_output(
    raw_text: str, provider_name: str, model: str
) -> AIExplanationResult:
    cleaned = raw_text.strip()
    # Strip optional markdown JSON fence
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*\n?", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\n?```\s*$", "", cleaned).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            explanation = str(parsed.get("explanation", "")).strip()
            suggested_fix = str(parsed.get("suggested_fix", "")).strip()
            if explanation:
                return AIExplanationResult(
                    explanation=explanation,
                    suggested_fix=suggested_fix,
                    provider=provider_name,
                    model=model,
                )
    except json.JSONDecodeError:
        pass

    # Fallback for smaller local models that reply in plain markdown
    code_match = _CODE_BLOCK_RE.search(raw_text)
    suggested = code_match.group(1).strip() if code_match else ""
    explanation_text = _CODE_BLOCK_RE.sub("", raw_text).strip() or raw_text.strip()
    return AIExplanationResult(
        explanation=explanation_text,
        suggested_fix=suggested,
        provider=provider_name,
        model=model,
    )


async def _verify_models_get(
    url: str,
    headers: dict[str, str],
    provider_label: str,
    timeout_seconds: float,
) -> KeyVerificationResult:
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.get(url, headers=headers)
    except httpx.TimeoutException:
        return KeyVerificationResult(
            ok=False,
            message=f"{provider_label} timed out while testing the key.",
        )
    except httpx.RequestError:
        return KeyVerificationResult(
            ok=False,
            message=f"Could not reach {provider_label} to verify the key.",
        )

    if resp.status_code in (401, 403):
        return KeyVerificationResult(
            ok=False,
            message=f"API key is not working: invalid or unauthorized key for {provider_label}.",
        )
    if resp.status_code == 400 and "api" in resp.text.lower() and "key" in resp.text.lower():
        return KeyVerificationResult(
            ok=False,
            message=f"API key is not working: invalid key for {provider_label}.",
        )
    if resp.status_code == 429:
        return KeyVerificationResult(
            ok=False,
            message=f"API key reached rate limit on {provider_label}.",
        )
    if resp.status_code >= 400:
        return KeyVerificationResult(
            ok=False,
            message=f"API key is not working: {provider_label} returned status {resp.status_code}.",
        )

    return KeyVerificationResult(
        ok=True,
        message=f"API key is working fine (verified with {provider_label}).",
    )


class OpenAIAdapter(AIProviderAdapter):
    provider_name = "openai"

    async def verify_key(
        self, api_key_or_token: str, timeout_seconds: float = 10.0
    ) -> KeyVerificationResult:
        return await _verify_models_get(
            url="https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {api_key_or_token}"},
            provider_label="OpenAI",
            timeout_seconds=timeout_seconds,
        )

    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        system_prompt, user_prompt = _build_prompts(context)
        payload = {
            "model": model,
            "max_tokens": context.reserved_output_tokens,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {api_key_or_token}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise AITimeoutError(
                "OpenAI timed out before returning a response. Please try again."
            ) from exc
        except httpx.RequestError as exc:
            raise AIUnavailableError(
                "Could not reach OpenAI. Check your network connection."
            ) from exc

        if resp.status_code in (401, 403):
            raise AIAuthError(
                "Your OpenAI API key is invalid or unauthorized. Update it in AI Settings."
            )
        if resp.status_code == 429:
            raise AIRateLimitError(
                "OpenAI rate limit or quota exceeded. Please wait and try again."
            )
        if resp.status_code >= 400:
            raise AIProviderError(
                f"OpenAI returned an error ({resp.status_code})."
            )

        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return _parse_model_output(content, self.provider_name, model)


class AnthropicAdapter(AIProviderAdapter):
    provider_name = "anthropic"

    async def verify_key(
        self, api_key_or_token: str, timeout_seconds: float = 10.0
    ) -> KeyVerificationResult:
        return await _verify_models_get(
            url="https://api.anthropic.com/v1/models",
            headers={
                "x-api-key": api_key_or_token,
                "anthropic-version": "2023-06-01",
            },
            provider_label="Anthropic",
            timeout_seconds=timeout_seconds,
        )

    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        system_prompt, user_prompt = _build_prompts(context)
        payload = {
            "model": model,
            "max_tokens": context.reserved_output_tokens,
            "temperature": 0.2,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        headers = {
            "x-api-key": api_key_or_token,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise AITimeoutError(
                "Anthropic timed out before returning a response. Please try again."
            ) from exc
        except httpx.RequestError as exc:
            raise AIUnavailableError(
                "Could not reach Anthropic. Check your network connection."
            ) from exc

        if resp.status_code in (401, 403):
            raise AIAuthError(
                "Your Anthropic API key is invalid or unauthorized. Update it in AI Settings."
            )
        if resp.status_code == 429:
            raise AIRateLimitError(
                "Anthropic rate limit exceeded. Please wait and try again."
            )
        if resp.status_code >= 400:
            raise AIProviderError(
                f"Anthropic returned an error ({resp.status_code})."
            )

        data = resp.json()
        blocks = data.get("content", [])
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        return _parse_model_output(text, self.provider_name, model)


class GeminiAdapter(AIProviderAdapter):
    provider_name = "gemini"

    async def verify_key(
        self, api_key_or_token: str, timeout_seconds: float = 10.0
    ) -> KeyVerificationResult:
        return await _verify_models_get(
            url="https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": api_key_or_token},
            provider_label="Google Gemini",
            timeout_seconds=timeout_seconds,
        )

    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        system_prompt, user_prompt = _build_prompts(context)
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": context.reserved_output_tokens,
            },
        }
        headers = {
            "x-goog-api-key": api_key_or_token,
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise AITimeoutError(
                "Google Gemini timed out before returning a response. Please try again."
            ) from exc
        except httpx.RequestError as exc:
            raise AIUnavailableError(
                "Could not reach Google Gemini. Check your network connection."
            ) from exc

        if resp.status_code in (400, 401, 403):
            body_text = resp.text.lower()
            if "api_key" in body_text or "api key" in body_text or resp.status_code in (401, 403):
                raise AIAuthError(
                    "Your Gemini API key is invalid or unauthorized. Update it in AI Settings."
                )
            raise AIProviderError(
                f"Google Gemini rejected the request ({resp.status_code})."
            )
        if resp.status_code == 429:
            raise AIRateLimitError(
                "Google Gemini rate limit exceeded. Please wait and try again."
            )
        if resp.status_code >= 400:
            raise AIProviderError(
                f"Google Gemini returned an error ({resp.status_code})."
            )

        data = resp.json()
        candidates = data.get("candidates", [])
        if not candidates:
            raise AIProviderError("Google Gemini returned no response candidates.")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts)
        return _parse_model_output(text, self.provider_name, model)


@dataclass(frozen=True)
class LocalHealthCheckResult:
    ok: bool
    message: str
    models: list[str]


class LocalTunnelAdapter(AIProviderAdapter):
    """OpenAI-compatible adapter for a user's own HTTPS tunnel endpoint."""

    provider_name = "local"

    def __init__(self, tunnel_url: str) -> None:
        self.tunnel_url = tunnel_url

    async def check_health(
        self, token: str, timeout_seconds: float = 8.0
    ) -> LocalHealthCheckResult:
        try:
            validated_url = validate_tunnel_url(self.tunnel_url)
        except TunnelURLValidationError as exc:
            return LocalHealthCheckResult(ok=False, message=str(exc), models=[])

        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.get(f"{validated_url}/v1/models", headers=headers)
        except (httpx.TimeoutException, httpx.RequestError):
            return LocalHealthCheckResult(
                ok=False,
                message="Your local model isn't responding",
                models=[],
            )

        if resp.status_code in (401, 403):
            return LocalHealthCheckResult(
                ok=False,
                message="Local endpoint rejected the tunnel token.",
                models=[],
            )
        if resp.status_code in (502, 503, 504):
            return LocalHealthCheckResult(
                ok=False,
                message="Your local model isn't responding",
                models=[],
            )
        if resp.status_code >= 400:
            return LocalHealthCheckResult(
                ok=False,
                message=f"Health check failed with status {resp.status_code} at /v1/models.",
                models=[],
            )

        models: list[str] = []
        try:
            payload = resp.json()
            for item in payload.get("data", []):
                model_id = item.get("id")
                if isinstance(model_id, str) and model_id.strip():
                    models.append(model_id.strip())
        except Exception:
            pass

        msg = (
            f"Connected to /v1/models ({len(models)} model(s) available)."
            if models
            else "Connected to /v1/models."
        )
        return LocalHealthCheckResult(ok=True, message=msg, models=models)

    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        try:
            validated_url = validate_tunnel_url(self.tunnel_url)
        except TunnelURLValidationError as exc:
            raise AIProviderError(str(exc), status_code=400) from exc

        system_prompt, user_prompt = _build_prompts(context)
        payload = {
            "model": model,
            "max_tokens": context.reserved_output_tokens,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if api_key_or_token:
            headers["Authorization"] = f"Bearer {api_key_or_token}"

        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    f"{validated_url}/v1/chat/completions",
                    headers=headers,
                    json=payload,
                )
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise AITimeoutError("Your local model isn't responding") from exc

        if resp.status_code in (401, 403):
            raise AIAuthError(
                "Your local model rejected the token. Check your tunnel token in AI Settings."
            )
        if resp.status_code == 429:
            raise AIRateLimitError(
                "Your local model endpoint returned a rate limit."
            )
        if resp.status_code in (502, 503, 504):
            raise AIUnavailableError("Your local model isn't responding")
        if resp.status_code >= 400:
            raise AIProviderError(
                f"Local model returned an error ({resp.status_code})."
            )

        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return _parse_model_output(content, self.provider_name, model)


DEFAULT_TOKENROUTER_BASE_URL = "https://api.tokenrouter.io/v1"


def normalize_tokenrouter_base_url(raw_url: str) -> str:
    """Validate and normalize a TokenRouter OpenAI-compatible base URL."""
    target = raw_url.strip() or DEFAULT_TOKENROUTER_BASE_URL
    validated = validate_tunnel_url(target)
    # If caller omitted /v1 path (e.g. https://api.tokenrouter.io), append /v1
    if validated.count("/") == 2:
        validated = f"{validated}/v1"
    return validated


class TokenRouterAdapter(AIProviderAdapter):
    provider_name = "tokenrouter"

    def __init__(self, base_url: str = DEFAULT_TOKENROUTER_BASE_URL) -> None:
        self.base_url = base_url

    async def verify_key(
        self, api_key_or_token: str, timeout_seconds: float = 10.0
    ) -> KeyVerificationResult:
        try:
            endpoint_base = normalize_tokenrouter_base_url(self.base_url)
        except TunnelURLValidationError as exc:
            return KeyVerificationResult(ok=False, message=str(exc))
        return await _verify_models_get(
            url=f"{endpoint_base}/models",
            headers={"Authorization": f"Bearer {api_key_or_token}"},
            provider_label="TokenRouter",
            timeout_seconds=timeout_seconds,
        )

    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        try:
            endpoint_base = normalize_tokenrouter_base_url(self.base_url)
        except TunnelURLValidationError as exc:
            raise AIProviderError(str(exc), status_code=400) from exc

        system_prompt, user_prompt = _build_prompts(context)
        payload = {
            "model": model,
            "max_tokens": context.reserved_output_tokens,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {api_key_or_token}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    f"{endpoint_base}/chat/completions",
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise AITimeoutError(
                "TokenRouter timed out before returning a response. Please try again."
            ) from exc
        except httpx.RequestError as exc:
            raise AIUnavailableError(
                "Could not reach TokenRouter. Check the Base URL and network connection."
            ) from exc

        if resp.status_code in (401, 403):
            raise AIAuthError(
                "Your TokenRouter API key is invalid or unauthorized. Update it in AI Settings."
            )
        if resp.status_code == 429:
            raise AIRateLimitError(
                "TokenRouter rate limit or quota exceeded. Please wait and try again."
            )
        if resp.status_code >= 400:
            raise AIProviderError(
                f"TokenRouter returned an error ({resp.status_code})."
            )

        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return _parse_model_output(content, self.provider_name, model)


CLOUD_ADAPTERS: dict[str, AIProviderAdapter] = {
    "openai": OpenAIAdapter(),
    "anthropic": AnthropicAdapter(),
    "gemini": GeminiAdapter(),
}


def get_cloud_adapter(provider: str, base_url: str = "") -> AIProviderAdapter:
    if provider == "tokenrouter":
        return TokenRouterAdapter(base_url=base_url or DEFAULT_TOKENROUTER_BASE_URL)
    adapter = CLOUD_ADAPTERS.get(provider)
    if adapter is None:
        raise AIProviderError(f"Unsupported cloud provider '{provider}'.", status_code=400)
    return adapter

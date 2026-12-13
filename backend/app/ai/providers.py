"""Cloud and local AI provider adapters built on a unified interface."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from .base import (
    AIAuthError,
    AIEditResult,
    AIExplanationResult,
    AIProviderAdapter,
    AIProviderError,
    AIRateLimitError,
    AITimeoutError,
    AIUnavailableError,
    KeyVerificationResult,
    ProposedEdit,
)
from .context import TrimmedEditContext, TrimmedErrorContext
from .validation import TunnelURLValidationError, validate_tunnel_url


_CODE_BLOCK_RE = re.compile(r"```(?:latex|tex)?\s*\n([\s\S]*?)```", re.IGNORECASE)
DEFAULT_TOKENROUTER_BASE_URL = "https://api.tokenrouter.io/v1"


def normalize_tokenrouter_base_url(raw_url: str) -> str:
    """Validate and normalize a TokenRouter OpenAI-compatible base URL."""
    target = raw_url.strip() or DEFAULT_TOKENROUTER_BASE_URL
    validated = validate_tunnel_url(target)
    if validated.count("/") == 2:
        validated = f"{validated}/v1"
    return validated


def _strip_json_fence(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*\n?", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\n?```\s*$", "", cleaned).strip()
    return cleaned


def _build_error_prompts(context: TrimmedErrorContext) -> tuple[str, str]:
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


TEX_WRITING_SYSTEM_PROMPT = (
    "You are a writing assistant inside a LaTeX editor. The user owns their document and makes all final decisions.\n\n"
    "Be concise and precise. Avoid filler, praise, and unnecessary apologies.\n\n"
    "When a request is clear, do it and state your assumptions in one sentence. When a request is ambiguous and a wrong guess would meaningfully change the document, ask one focused question before editing. Don't ask about small, low-risk choices.\n\n"
    "Never imply you have changed the document unless the user has approved a specific change. Present edits as the exact text to replace, with the line or section they apply to, and say what you left unchanged.\n\n"
    "If you can't verify something (for example, whether a package is installed or whether a compile will succeed), say so rather than guessing.\n\n"
    "Format your response using these XML tags (do NOT wrap in JSON or markdown fences):\n"
    "<reply>\nYour concise message to the user.\n</reply>\n"
    'If proposing edits, include one or more <edit location="line or section"> blocks:\n'
    "<edit location=\"Introduction, paragraph 1\">\n"
    "<target>exact verbatim text from the file to replace</target>\n"
    "<replacement>new LaTeX text</replacement>\n"
    "</edit>\n"
    "Omit <edit> blocks when asking a question or answering without proposing changes."
)


_REPLY_TAG_RE = re.compile(r"<reply>\s*([\s\S]*?)\s*</reply>", re.IGNORECASE)
_EDIT_BLOCK_RE = re.compile(r"<edit([^>]*)>([\s\S]*?)</edit>", re.IGNORECASE)
_LOC_ATTR_RE = re.compile(r'location\s*=\s*["\']([^"\']*)["\']', re.IGNORECASE)
_TARGET_TAG_RE = re.compile(r"<target>([\s\S]*?)</target>", re.IGNORECASE)
_REPLACEMENT_TAG_RE = re.compile(r"<replacement>([\s\S]*?)</replacement>", re.IGNORECASE)


def _strip_latex_fence(text: str) -> str:
    cleaned = text.strip("\r\n")
    m = _CODE_BLOCK_RE.fullmatch(cleaned.strip())
    if m:
        return m.group(1).strip("\r\n")
    return cleaned


def _build_edit_prompts(context: TrimmedEditContext) -> tuple[str | None, str]:
    system_prompt = TEX_WRITING_SYSTEM_PROMPT if context.include_system_prompt else None
    history_block = (
        f"Recent conversation:\n{context.chat_history_text}\n\n"
        if context.chat_history_text
        else ""
    )
    format_reminder = (
        ""
        if context.include_system_prompt
        else 'Respond using <reply>...</reply> and optional <edit location="..."><target>...</target><replacement>...</replacement></edit> tags.\n\n'
    )
    user_prompt = (
        f"Project files: {context.project_files_summary}\n"
        f"Active file: {context.file_path}\n\n"
        f"Current file content:\n```latex\n{context.file_content}\n```\n\n"
        f"{history_block}"
        f"{format_reminder}"
        f"User instruction: {context.user_instruction}"
    )
    return system_prompt, user_prompt


def _parse_error_output(
    raw_text: str, provider_name: str, model: str
) -> AIExplanationResult:
    cleaned = _strip_json_fence(raw_text)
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

    code_match = _CODE_BLOCK_RE.search(raw_text)
    suggested = code_match.group(1).strip() if code_match else ""
    explanation_text = _CODE_BLOCK_RE.sub("", raw_text).strip() or raw_text.strip()
    return AIExplanationResult(
        explanation=explanation_text,
        suggested_fix=suggested,
        provider=provider_name,
        model=model,
    )


def _parse_edit_output(
    raw_text: str, provider_name: str, model: str
) -> AIEditResult:
    # 1. Preferred XML-tag format (handles LaTeX backslashes and newlines cleanly)
    reply_match = _REPLY_TAG_RE.search(raw_text)
    edit_blocks = _EDIT_BLOCK_RE.findall(raw_text)
    if reply_match or edit_blocks:
        edits: list[ProposedEdit] = []
        for attrs, body in edit_blocks:
            loc_match = _LOC_ATTR_RE.search(attrs or "")
            location = (loc_match.group(1) if loc_match else "Document").strip() or "Document"
            tgt_match = _TARGET_TAG_RE.search(body)
            rep_match = _REPLACEMENT_TAG_RE.search(body)
            if not rep_match:
                continue
            target = _strip_latex_fence(tgt_match.group(1)) if tgt_match else ""
            replacement = _strip_latex_fence(rep_match.group(1))
            if not replacement.strip():
                continue
            edits.append(
                ProposedEdit(
                    location=location,
                    target=target if target != "" else "__APPEND_BEFORE_END__",
                    replacement=replacement,
                )
            )
        reply = (
            reply_match.group(1).strip()
            if reply_match
            else _EDIT_BLOCK_RE.sub("", raw_text).strip() or "Proposed edit ready for review."
        )
        return AIEditResult(
            reply=reply,
            edits=edits,
            provider=provider_name,
            model=model,
        )

    # 2. Fallback JSON parsing (including strict=False, truncated outer brace, or updated_code)
    cleaned = _strip_json_fence(raw_text)
    if "{" in cleaned:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        tail = cleaned[start:].rstrip()
        attempts = [tail, f"{tail}}}"]
        if end > start:
            attempts.append(cleaned[start : end + 1])
        parsed = None
        for attempt in attempts:
            try:
                parsed = json.loads(attempt, strict=False)
                break
            except json.JSONDecodeError:
                continue
        if isinstance(parsed, dict):
            reply = str(parsed.get("reply", "")).strip() or "Proposed edit ready for review."
            edits = []
            raw_edits = parsed.get("edits")
            if isinstance(raw_edits, list):
                for item in raw_edits:
                    if not isinstance(item, dict):
                        continue
                    target = item.get("target")
                    replacement = item.get("replacement")
                    location = str(item.get("location") or "Document").strip()
                    if isinstance(replacement, str) and replacement.strip():
                        tgt_str = target if isinstance(target, str) and target != "" else "__APPEND_BEFORE_END__"
                        edits.append(
                            ProposedEdit(
                                location=location,
                                target=tgt_str,
                                replacement=replacement,
                            )
                        )
            if not edits and isinstance(parsed.get("updated_code"), str) and parsed["updated_code"].strip():
                edits.append(
                    ProposedEdit(
                        location="Full document",
                        target="__FULL_DOCUMENT__",
                        replacement=parsed["updated_code"],
                    )
                )
            return AIEditResult(
                reply=reply,
                edits=edits,
                provider=provider_name,
                model=model,
            )

    # 3. Fallback markdown code block: wrap any ```latex code block as a proposed edit
    code_match = _CODE_BLOCK_RE.search(raw_text)
    if code_match:
        code_text = code_match.group(1).strip("\r\n")
        if code_text.strip():
            prose = _CODE_BLOCK_RE.sub("", raw_text).strip() or "Proposed LaTeX snippet ready for review."
            is_full_doc = "\\documentclass" in code_text
            return AIEditResult(
                reply=prose,
                edits=[
                    ProposedEdit(
                        location="Full document" if is_full_doc else "Before \\end{document}",
                        target="__FULL_DOCUMENT__" if is_full_doc else "__APPEND_BEFORE_END__",
                        replacement=code_text,
                    )
                ],
                provider=provider_name,
                model=model,
            )

    return AIEditResult(
        reply=raw_text.strip() or "Done.",
        edits=[],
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


def _build_timeout(read_seconds: float) -> httpx.Timeout:
    return httpx.Timeout(read_seconds, connect=min(10.0, read_seconds))


def _extract_error_detail(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])[:220]
            if data.get("detail"):
                return str(data["detail"])[:220]
    except Exception:
        pass
    return ""


async def _post_openai_compatible(
    url: str,
    headers: dict[str, str],
    model: str,
    system_prompt: str | None,
    user_prompt: str,
    max_tokens: int,
    timeout_seconds: float,
    provider_label: str,
    is_local: bool = False,
) -> str:
    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_prompt})
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "messages": messages,
    }
    try:
        async with httpx.AsyncClient(timeout=_build_timeout(timeout_seconds)) as client:
            resp = await client.post(url, headers=headers, json=payload)
    except httpx.TimeoutException as exc:
        if is_local:
            raise AITimeoutError("Your local model isn't responding") from exc
        raise AITimeoutError(
            f"{provider_label} timed out after {int(timeout_seconds)}s. Try a faster model or shorter instruction."
        ) from exc
    except httpx.RequestError as exc:
        if is_local:
            raise AIUnavailableError("Your local model isn't responding") from exc
        raise AIUnavailableError(
            f"Could not reach {provider_label}. Check your network connection."
        ) from exc

    if resp.status_code in (401, 403):
        if is_local:
            raise AIAuthError(
                "Your local model rejected the token. Check your tunnel token in AI Settings."
            )
        raise AIAuthError(
            f"Your {provider_label} API key is invalid or unauthorized. Update it in AI Settings."
        )
    if resp.status_code == 429:
        raise AIRateLimitError(
            f"{provider_label} rate limit or quota exceeded. Please wait and try again."
        )
    if is_local and resp.status_code in (502, 503, 504):
        raise AIUnavailableError("Your local model isn't responding")
    if resp.status_code >= 400:
        detail = _extract_error_detail(resp)
        suffix = f": {detail}" if detail else ""
        raise AIProviderError(
            f"{provider_label} returned an error ({resp.status_code}){suffix}"
        )

    data = resp.json()
    return str(data["choices"][0]["message"]["content"])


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

    async def _complete(
        self,
        model: str,
        api_key: str,
        system_prompt: str | None,
        user_prompt: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> str:
        return await _post_openai_compatible(
            url="https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
            timeout_seconds=timeout_seconds,
            provider_label="OpenAI",
        )

    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        sys_p, usr_p = _build_error_prompts(context)
        text = await self._complete(
            model, api_key_or_token, sys_p, usr_p, context.reserved_output_tokens, timeout_seconds
        )
        return _parse_error_output(text, self.provider_name, model)

    async def chat_edit_latex(
        self,
        context: TrimmedEditContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIEditResult:
        sys_p, usr_p = _build_edit_prompts(context)
        text = await self._complete(
            model, api_key_or_token, sys_p, usr_p, context.reserved_output_tokens, timeout_seconds
        )
        return _parse_edit_output(text, self.provider_name, model)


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

    async def _complete(
        self,
        model: str,
        api_key: str,
        system_prompt: str | None,
        user_prompt: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> str:
        payload: dict[str, object] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        if system_prompt:
            payload["system"] = system_prompt
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=_build_timeout(timeout_seconds)) as client:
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
        return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")

    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        sys_p, usr_p = _build_error_prompts(context)
        text = await self._complete(
            model, api_key_or_token, sys_p, usr_p, context.reserved_output_tokens, timeout_seconds
        )
        return _parse_error_output(text, self.provider_name, model)

    async def chat_edit_latex(
        self,
        context: TrimmedEditContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIEditResult:
        sys_p, usr_p = _build_edit_prompts(context)
        text = await self._complete(
            model, api_key_or_token, sys_p, usr_p, context.reserved_output_tokens, timeout_seconds
        )
        return _parse_edit_output(text, self.provider_name, model)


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

    async def _complete(
        self,
        model: str,
        api_key: str,
        system_prompt: str | None,
        user_prompt: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )
        payload: dict[str, object] = {
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=_build_timeout(timeout_seconds)) as client:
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
        return "".join(p.get("text", "") for p in parts)

    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        sys_p, usr_p = _build_error_prompts(context)
        text = await self._complete(
            model, api_key_or_token, sys_p, usr_p, context.reserved_output_tokens, timeout_seconds
        )
        return _parse_error_output(text, self.provider_name, model)

    async def chat_edit_latex(
        self,
        context: TrimmedEditContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIEditResult:
        sys_p, usr_p = _build_edit_prompts(context)
        text = await self._complete(
            model, api_key_or_token, sys_p, usr_p, context.reserved_output_tokens, timeout_seconds
        )
        return _parse_edit_output(text, self.provider_name, model)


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

    async def _complete(
        self,
        model: str,
        token: str,
        system_prompt: str | None,
        user_prompt: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> str:
        try:
            validated_url = validate_tunnel_url(self.tunnel_url)
        except TunnelURLValidationError as exc:
            raise AIProviderError(str(exc), status_code=400) from exc

        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        return await _post_openai_compatible(
            url=f"{validated_url}/v1/chat/completions",
            headers=headers,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
            timeout_seconds=timeout_seconds,
            provider_label="Local model",
            is_local=True,
        )

    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        sys_p, usr_p = _build_error_prompts(context)
        text = await self._complete(
            model, api_key_or_token, sys_p, usr_p, context.reserved_output_tokens, timeout_seconds
        )
        return _parse_error_output(text, self.provider_name, model)

    async def chat_edit_latex(
        self,
        context: TrimmedEditContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIEditResult:
        sys_p, usr_p = _build_edit_prompts(context)
        text = await self._complete(
            model, api_key_or_token, sys_p, usr_p, context.reserved_output_tokens, timeout_seconds
        )
        return _parse_edit_output(text, self.provider_name, model)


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

    async def _complete(
        self,
        model: str,
        api_key: str,
        system_prompt: str | None,
        user_prompt: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> str:
        try:
            endpoint_base = normalize_tokenrouter_base_url(self.base_url)
        except TunnelURLValidationError as exc:
            raise AIProviderError(str(exc), status_code=400) from exc

        return await _post_openai_compatible(
            url=f"{endpoint_base}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
            timeout_seconds=timeout_seconds,
            provider_label="TokenRouter",
        )

    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        sys_p, usr_p = _build_error_prompts(context)
        text = await self._complete(
            model, api_key_or_token, sys_p, usr_p, context.reserved_output_tokens, timeout_seconds
        )
        return _parse_error_output(text, self.provider_name, model)

    async def chat_edit_latex(
        self,
        context: TrimmedEditContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIEditResult:
        sys_p, usr_p = _build_edit_prompts(context)
        text = await self._complete(
            model, api_key_or_token, sys_p, usr_p, context.reserved_output_tokens, timeout_seconds
        )
        return _parse_edit_output(text, self.provider_name, model)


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

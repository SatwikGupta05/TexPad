"""Stateless AI key check, local tunnel health check, error explanation, and LaTeX chat endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..ai.base import AIProviderAdapter, AIProviderError
from ..ai.context import (
    build_trimmed_edit_context,
    build_trimmed_error_context,
    get_cloud_model_limit,
)
from ..ai.providers import (
    LocalTunnelAdapter,
    get_cloud_adapter,
    normalize_tokenrouter_base_url,
)
from ..ai.ratelimit import PerUserRateLimiter
from ..ai.validation import TunnelURLValidationError, validate_tunnel_url
from ..config import Settings
from ..schemas import (
    AIChatResponse,
    AIProposedEditSchema,
    AITestKeyRequest,
    AITestKeyResponse,
    ExplainErrorResponse,
    LocalHealthCheckSchema,
    StatelessAIChatRequest,
    StatelessAIConfig,
    StatelessExplainErrorRequest,
    StatelessLocalTestRequest,
)
from ..storage import InvalidStoragePathError, LocalObjectStorage

router = APIRouter(prefix="/api", tags=["ai"])


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_rate_limiter(request: Request) -> PerUserRateLimiter:
    return request.app.state.ai_rate_limiter


def _client_rate_key(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return "default"


def _resolve_stateless_target(
    ai_config: StatelessAIConfig,
    settings: Settings,
    for_chat_edit: bool = False,
) -> tuple[str, AIProviderAdapter, str, str, int, float]:
    """Validate per-request AI config and return execution parameters without storing secrets."""
    if ai_config.mode == "local":
        tunnel_url = ai_config.local_url.strip()
        if not tunnel_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Configure your Local model tunnel URL in AI Settings first.",
            )
        try:
            tunnel_url = validate_tunnel_url(tunnel_url)
        except TunnelURLValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            )

        local_model = ai_config.local_model.strip()
        if not local_model:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Enter a local model name in AI Settings first.",
            )

        timeout_s = (
            settings.ai_chat_local_timeout_seconds
            if for_chat_edit
            else settings.ai_local_timeout_seconds
        )
        return (
            "local",
            LocalTunnelAdapter(tunnel_url),
            local_model,
            ai_config.local_token.strip(),
            int(ai_config.local_context_tokens),
            timeout_s,
        )

    cloud_key = ai_config.cloud_api_key.strip()
    if not cloud_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add an API key in AI Settings to use the AI assistant.",
        )

    base_url = ai_config.cloud_base_url.strip()
    if ai_config.cloud_provider == "tokenrouter":
        try:
            base_url = normalize_tokenrouter_base_url(base_url)
        except TunnelURLValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            )

    timeout_s = (
        settings.ai_chat_cloud_timeout_seconds
        if for_chat_edit
        else settings.ai_cloud_timeout_seconds
    )
    return (
        "cloud",
        get_cloud_adapter(ai_config.cloud_provider, base_url=base_url),
        ai_config.cloud_model.strip(),
        cloud_key,
        get_cloud_model_limit(ai_config.cloud_model.strip()),
        timeout_s,
    )


@router.post("/ai/test-key", response_model=AITestKeyResponse)
async def test_cloud_api_key(
    payload: AITestKeyRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AITestKeyResponse:
    """Verify a user-supplied API key without saving it on the server."""
    candidate_key = (payload.cloud_api_key or "").strip()
    if not candidate_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enter an API key to test.",
        )

    base_url = payload.cloud_base_url.strip()
    if payload.cloud_provider == "tokenrouter":
        try:
            base_url = normalize_tokenrouter_base_url(base_url)
        except TunnelURLValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            )

    adapter = get_cloud_adapter(payload.cloud_provider, base_url=base_url)
    result = await adapter.verify_key(
        api_key_or_token=candidate_key,
        timeout_seconds=min(10.0, settings.ai_cloud_timeout_seconds),
    )
    return AITestKeyResponse(
        ok=result.ok,
        message=result.message,
        provider=payload.cloud_provider,
    )


@router.post("/ai/test-local", response_model=LocalHealthCheckSchema)
async def test_local_tunnel(
    payload: StatelessLocalTestRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> LocalHealthCheckSchema:
    """Validate and ping a user's HTTPS local model tunnel /v1/models endpoint."""
    try:
        validated_url = validate_tunnel_url(payload.local_url)
    except TunnelURLValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        )

    adapter = LocalTunnelAdapter(validated_url)
    hc = await adapter.check_health(
        token=payload.local_token.strip(),
        timeout_seconds=min(8.0, settings.ai_local_timeout_seconds),
    )
    return LocalHealthCheckSchema(ok=hc.ok, message=hc.message, models=hc.models)


@router.post("/ai/explain-error", response_model=ExplainErrorResponse)
async def explain_compile_error(
    request: Request,
    payload: StatelessExplainErrorRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[PerUserRateLimiter, Depends(get_rate_limiter)],
) -> ExplainErrorResponse:
    """Relay a compile-error explanation request without storing keys or document text."""
    rate_key = _client_rate_key(request)
    if not rate_limiter.check_and_record(rate_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before sending another AI request.",
        )

    try:
        norm_path = LocalObjectStorage.normalize_relative_path(payload.file)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    mode, adapter, model_name, secret_val, context_limit, timeout_s = (
        _resolve_stateless_target(payload.ai_config, settings)
    )
    trimmed = build_trimmed_error_context(
        source=payload.source_text,
        file_name=norm_path,
        error_line=payload.line,
        error_message=payload.message,
        context_limit_tokens=context_limit,
    )
    try:
        result = await adapter.explain_compile_error(
            context=trimmed,
            model=model_name,
            api_key_or_token=secret_val,
            timeout_seconds=timeout_s,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    return ExplainErrorResponse(
        explanation=result.explanation,
        suggested_fix=result.suggested_fix,
        provider=result.provider,
        model=result.model,
        mode=mode,
        usage_count=1,
        estimated_input_tokens=trimmed.estimated_input_tokens,
        context_limit_tokens=trimmed.context_limit_tokens,
        reserved_output_tokens=trimmed.reserved_output_tokens,
        was_trimmed=trimmed.was_trimmed,
    )


@router.post("/ai/chat", response_model=AIChatResponse)
async def chat_with_latex(
    request: Request,
    payload: StatelessAIChatRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[PerUserRateLimiter, Depends(get_rate_limiter)],
) -> AIChatResponse:
    """Relay an editor AI chat request without storing keys, history, or document text."""
    rate_key = _client_rate_key(request)
    if not rate_limiter.check_and_record(rate_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before sending another AI request.",
        )

    try:
        norm_path = LocalObjectStorage.normalize_relative_path(payload.file)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    mode, adapter, model_name, secret_val, context_limit, timeout_s = (
        _resolve_stateless_target(payload.ai_config, settings, for_chat_edit=True)
    )
    include_system_prompt = len(payload.history) == 0
    trimmed = build_trimmed_edit_context(
        file_path=norm_path,
        source=payload.source_text,
        project_paths=payload.project_paths or [norm_path],
        user_instruction=payload.instruction,
        history=[(t.role, t.content) for t in payload.history],
        context_limit_tokens=context_limit,
        include_system_prompt=include_system_prompt,
    )
    try:
        result = await adapter.chat_edit_latex(
            context=trimmed,
            model=model_name,
            api_key_or_token=secret_val,
            timeout_seconds=timeout_s,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    return AIChatResponse(
        reply=result.reply,
        file=norm_path,
        edits=[
            AIProposedEditSchema(
                location=e.location,
                target=e.target,
                replacement=e.replacement,
            )
            for e in result.edits
        ],
        system_prompt_sent=include_system_prompt,
        provider=result.provider,
        model=result.model,
        mode=mode,
        usage_count=1,
        estimated_input_tokens=trimmed.estimated_input_tokens,
        context_limit_tokens=trimmed.context_limit_tokens,
        was_trimmed=trimmed.was_trimmed,
    )

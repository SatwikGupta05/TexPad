"""AI settings, local model health check, and compile-error explanation endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from ..ai.base import AIProviderAdapter, AIProviderError
from ..ai.context import (
    build_trimmed_edit_context,
    build_trimmed_error_context,
    get_cloud_model_limit,
)
from ..ai.crypto import SecretStore
from ..ai.providers import (
    DEFAULT_TOKENROUTER_BASE_URL,
    LocalTunnelAdapter,
    get_cloud_adapter,
    normalize_tokenrouter_base_url,
)
from ..ai.ratelimit import PerUserRateLimiter
from ..ai.validation import TunnelURLValidationError, validate_tunnel_url
from ..config import Settings
from ..database import get_connection, utc_now_iso
from ..schemas import (
    AIChatRequest,
    AIChatResponse,
    AIProposedEditSchema,
    AISettingsResponse,
    AISettingsUpdateRequest,
    AITestKeyRequest,
    AITestKeyResponse,
    ExplainErrorRequest,
    ExplainErrorResponse,
    LocalHealthCheckSchema,
)
from ..storage import InvalidStoragePathError, LocalObjectStorage

router = APIRouter(prefix="/api", tags=["ai"])


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_storage(request: Request) -> LocalObjectStorage:
    return request.app.state.storage


def get_secrets(request: Request) -> SecretStore:
    return request.app.state.secrets


def get_rate_limiter(request: Request) -> PerUserRateLimiter:
    return request.app.state.ai_rate_limiter


def _resolve_user_id(x_user_id: str | None) -> str:
    cleaned = (x_user_id or "").strip()
    return cleaned[:64] if cleaned else "default"


def _ensure_ai_settings_row(conn, user_id: str):
    row = conn.execute(
        "SELECT * FROM ai_settings WHERE user_id = ?", (user_id,)
    ).fetchone()
    if row is not None:
        return row
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO ai_settings (
            user_id, mode, cloud_provider, cloud_model, encrypted_cloud_key,
            local_url, local_model, encrypted_local_token, local_context_tokens,
            usage_count, updated_at
        )
        VALUES (?, 'cloud', 'openai', 'gpt-4o-mini', '', '', '', '', 4096, 0, ?)
        """,
        (user_id, now),
    )
    return conn.execute(
        "SELECT * FROM ai_settings WHERE user_id = ?", (user_id,)
    ).fetchone()


def _row_to_response(
    row, health_check: LocalHealthCheckSchema | None = None
) -> AISettingsResponse:
    return AISettingsResponse(
        mode=row["mode"],
        cloud_provider=row["cloud_provider"],
        cloud_model=row["cloud_model"],
        cloud_base_url=row["cloud_base_url"] or DEFAULT_TOKENROUTER_BASE_URL,
        has_cloud_key=bool(row["encrypted_cloud_key"]),
        local_url=row["local_url"],
        local_model=row["local_model"],
        has_local_token=bool(row["encrypted_local_token"]),
        local_context_tokens=row["local_context_tokens"],
        usage_count=row["usage_count"],
        health_check=health_check,
    )


@router.get("/ai/settings", response_model=AISettingsResponse)
def get_ai_settings(
    settings: Annotated[Settings, Depends(get_settings)],
    x_user_id: Annotated[str | None, Header()] = None,
) -> AISettingsResponse:
    user_id = _resolve_user_id(x_user_id)
    with get_connection(settings.db_path) as conn:
        row = _ensure_ai_settings_row(conn, user_id)
    return _row_to_response(row)


@router.put("/ai/settings", response_model=AISettingsResponse)
async def update_ai_settings(
    payload: AISettingsUpdateRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    secrets: Annotated[SecretStore, Depends(get_secrets)],
    x_user_id: Annotated[str | None, Header()] = None,
) -> AISettingsResponse:
    user_id = _resolve_user_id(x_user_id)
    validated_local_url = ""
    if payload.local_url.strip():
        try:
            validated_local_url = validate_tunnel_url(payload.local_url)
        except TunnelURLValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            )
    elif payload.mode == "local":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tunnel URL is required when Local model mode is selected.",
        )

    validated_cloud_base_url = ""
    if payload.cloud_provider == "tokenrouter" or payload.cloud_base_url.strip():
        try:
            validated_cloud_base_url = normalize_tokenrouter_base_url(
                payload.cloud_base_url
            )
        except TunnelURLValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            )

    now = utc_now_iso()
    with get_connection(settings.db_path) as conn:
        existing = _ensure_ai_settings_row(conn, user_id)

        encrypted_cloud_key = existing["encrypted_cloud_key"]
        if payload.clear_cloud_key:
            encrypted_cloud_key = ""
        elif payload.cloud_api_key is not None and payload.cloud_api_key.strip():
            encrypted_cloud_key = secrets.encrypt(payload.cloud_api_key.strip())

        encrypted_local_token = existing["encrypted_local_token"]
        if payload.clear_local_token:
            encrypted_local_token = ""
        elif payload.local_token is not None and payload.local_token.strip():
            encrypted_local_token = secrets.encrypt(payload.local_token.strip())

        conn.execute(
            """
            UPDATE ai_settings
            SET mode = ?,
                cloud_provider = ?,
                cloud_model = ?,
                cloud_base_url = ?,
                encrypted_cloud_key = ?,
                local_url = ?,
                local_model = ?,
                encrypted_local_token = ?,
                local_context_tokens = ?,
                updated_at = ?
            WHERE user_id = ?
            """,
            (
                payload.mode,
                payload.cloud_provider,
                payload.cloud_model.strip(),
                validated_cloud_base_url,
                encrypted_cloud_key,
                validated_local_url,
                payload.local_model.strip(),
                encrypted_local_token,
                payload.local_context_tokens,
                now,
                user_id,
            ),
        )
        updated = conn.execute(
            "SELECT * FROM ai_settings WHERE user_id = ?", (user_id,)
        ).fetchone()

    health_check: LocalHealthCheckSchema | None = None
    if payload.mode == "local" and validated_local_url:
        token_plain = (
            secrets.decrypt(updated["encrypted_local_token"])
            if updated["encrypted_local_token"]
            else ""
        )
        adapter = LocalTunnelAdapter(validated_local_url)
        hc = await adapter.check_health(
            token=token_plain,
            timeout_seconds=min(8.0, settings.ai_local_timeout_seconds),
        )
        health_check = LocalHealthCheckSchema(
            ok=hc.ok, message=hc.message, models=hc.models
        )

    return _row_to_response(updated, health_check=health_check)


@router.post("/ai/test-key", response_model=AITestKeyResponse)
async def test_cloud_api_key(
    payload: AITestKeyRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    secrets: Annotated[SecretStore, Depends(get_secrets)],
    x_user_id: Annotated[str | None, Header()] = None,
) -> AITestKeyResponse:
    user_id = _resolve_user_id(x_user_id)
    candidate_key = (payload.cloud_api_key or "").strip()

    with get_connection(settings.db_path) as conn:
        row = _ensure_ai_settings_row(conn, user_id)

    if not candidate_key:
        if row["encrypted_cloud_key"]:
            candidate_key = secrets.decrypt(row["encrypted_cloud_key"])
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Enter an API key or save one first to test.",
            )

    base_url = payload.cloud_base_url.strip() or (row["cloud_base_url"] or "")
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


def _resolve_execution_target(
    ai_row,
    secrets: SecretStore,
    settings: Settings,
    for_chat_edit: bool = False,
) -> tuple[str, AIProviderAdapter, str, str, int, float]:
    """Return (mode, adapter, model, secret, context_limit, timeout_seconds)."""
    mode = ai_row["mode"]
    if mode == "local":
        tunnel_url = (ai_row["local_url"] or "").strip()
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
        local_model = (ai_row["local_model"] or "").strip()
        if not local_model:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Enter a local model name in AI Settings first.",
            )
        token_plain = (
            secrets.decrypt(ai_row["encrypted_local_token"])
            if ai_row["encrypted_local_token"]
            else ""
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
            token_plain,
            int(ai_row["local_context_tokens"]),
            timeout_s,
        )

    if not ai_row["encrypted_cloud_key"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add an API key in AI Settings to use the AI assistant.",
        )
    cloud_key = secrets.decrypt(ai_row["encrypted_cloud_key"])
    cloud_provider = ai_row["cloud_provider"]
    cloud_model = ai_row["cloud_model"]
    cloud_base_url = ai_row["cloud_base_url"] or ""
    timeout_s = (
        settings.ai_chat_cloud_timeout_seconds
        if for_chat_edit
        else settings.ai_cloud_timeout_seconds
    )
    return (
        "cloud",
        get_cloud_adapter(cloud_provider, base_url=cloud_base_url),
        cloud_model,
        cloud_key,
        get_cloud_model_limit(cloud_model),
        timeout_s,
    )


def _increment_usage_count(db_path, user_id: str) -> int:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE ai_settings
            SET usage_count = usage_count + 1, updated_at = ?
            WHERE user_id = ?
            """,
            (now, user_id),
        )
        return int(
            conn.execute(
                "SELECT usage_count FROM ai_settings WHERE user_id = ?", (user_id,)
            ).fetchone()["usage_count"]
        )


@router.post("/projects/{project_id}/ai/explain-error", response_model=ExplainErrorResponse)
async def explain_compile_error(
    project_id: str,
    payload: ExplainErrorRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
    secrets: Annotated[SecretStore, Depends(get_secrets)],
    rate_limiter: Annotated[PerUserRateLimiter, Depends(get_rate_limiter)],
    x_user_id: Annotated[str | None, Header()] = None,
) -> ExplainErrorResponse:
    user_id = _resolve_user_id(x_user_id)
    if not rate_limiter.check_and_record(user_id):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before sending another AI request.",
        )

    try:
        norm_path = storage.normalize_relative_path(payload.file)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    with get_connection(settings.db_path) as conn:
        proj = conn.execute(
            "SELECT id FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if proj is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Project not found."
            )
        file_row = conn.execute(
            "SELECT kind FROM project_files WHERE project_id = ? AND path = ?",
            (project_id, norm_path),
        ).fetchone()
        ai_row = _ensure_ai_settings_row(conn, user_id)

    source_text = ""
    if file_row is not None and file_row["kind"] == "text":
        try:
            source_text = storage.get_bytes(project_id, norm_path).decode(
                "utf-8", errors="replace"
            )
        except FileNotFoundError:
            source_text = ""

    mode, adapter, model_name, secret_val, context_limit, timeout_s = (
        _resolve_execution_target(ai_row, secrets, settings)
    )
    trimmed = build_trimmed_error_context(
        source=source_text,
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

    new_count = _increment_usage_count(settings.db_path, user_id)
    return ExplainErrorResponse(
        explanation=result.explanation,
        suggested_fix=result.suggested_fix,
        provider=result.provider,
        model=result.model,
        mode=mode,
        usage_count=new_count,
        estimated_input_tokens=trimmed.estimated_input_tokens,
        context_limit_tokens=trimmed.context_limit_tokens,
        reserved_output_tokens=trimmed.reserved_output_tokens,
        was_trimmed=trimmed.was_trimmed,
    )


@router.post("/projects/{project_id}/ai/chat", response_model=AIChatResponse)
async def chat_with_latex(
    project_id: str,
    payload: AIChatRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
    secrets: Annotated[SecretStore, Depends(get_secrets)],
    rate_limiter: Annotated[PerUserRateLimiter, Depends(get_rate_limiter)],
    x_user_id: Annotated[str | None, Header()] = None,
) -> AIChatResponse:
    user_id = _resolve_user_id(x_user_id)
    if not rate_limiter.check_and_record(user_id):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before sending another AI request.",
        )

    try:
        norm_path = storage.normalize_relative_path(payload.file)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    with get_connection(settings.db_path) as conn:
        proj = conn.execute(
            "SELECT id FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if proj is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Project not found."
            )
        file_row = conn.execute(
            "SELECT id, kind FROM project_files WHERE project_id = ? AND path = ?",
            (project_id, norm_path),
        ).fetchone()
        if file_row is None or file_row["kind"] != "text":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target file must be an existing text file in the project.",
            )
        all_paths = [
            r["path"]
            for r in conn.execute(
                "SELECT path FROM project_files WHERE project_id = ? ORDER BY path ASC",
                (project_id,),
            ).fetchall()
        ]
        ai_row = _ensure_ai_settings_row(conn, user_id)

    try:
        source_text = storage.get_bytes(project_id, norm_path).decode(
            "utf-8", errors="replace"
        )
    except FileNotFoundError:
        source_text = ""

    mode, adapter, model_name, secret_val, context_limit, timeout_s = (
        _resolve_execution_target(ai_row, secrets, settings, for_chat_edit=True)
    )
    include_system_prompt = len(payload.history) == 0
    trimmed = build_trimmed_edit_context(
        file_path=norm_path,
        source=source_text,
        project_paths=all_paths,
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

    # Do not modify the user's document automatically; return proposed edits for explicit approval.
    new_count = _increment_usage_count(settings.db_path, user_id)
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
        usage_count=new_count,
        estimated_input_tokens=trimmed.estimated_input_tokens,
        context_limit_tokens=trimmed.context_limit_tokens,
        was_trimmed=trimmed.was_trimmed,
    )

"""Stateless LaTeX compilation and SyncTeX lookup endpoints."""

from __future__ import annotations

import base64
import binascii
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..compiler import compile_in_memory
from ..config import Settings
from ..images import detect_magic_format
from ..schemas import (
    StatelessCompileRequest,
    StatelessCompileResponse,
    StatelessSyncTexRequest,
    SyncTexResponse,
)
from ..storage import InvalidStoragePathError, LocalObjectStorage
from ..synctex import lookup_synctex_location_bytes

router = APIRouter(prefix="/api", tags=["compile"])

_TEXT_EXTENSIONS = {".tex", ".bib", ".cls", ".sty", ".txt", ".md"}
_BINARY_EXTENSIONS = {".png", ".jpg", ".jpeg", ".pdf"}
_MAX_TOTAL_COMPILE_BYTES = 25 * 1024 * 1024


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


@router.post("/compile", response_model=StatelessCompileResponse)
def stateless_compile(
    payload: StatelessCompileRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> StatelessCompileResponse:
    """Compile project files in a disposable temp folder and discard them immediately."""
    try:
        main_file = LocalObjectStorage.normalize_relative_path(payload.main_file)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    files_map: dict[str, bytes] = {}
    total_bytes = 0

    for item in payload.files:
        try:
            norm_path = LocalObjectStorage.normalize_relative_path(item.path)
        except InvalidStoragePathError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            )

        try:
            raw_bytes = base64.b64decode(item.content_base64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid base64 payload for '{norm_path}'.",
            )

        total_bytes += len(raw_bytes)
        if total_bytes > _MAX_TOTAL_COMPILE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_ENTITY_TOO_LARGE
                if hasattr(status, "HTTP_413_CONTENT_ENTITY_TOO_LARGE")
                else status.HTTP_400_BAD_REQUEST,
                detail="Total project compile payload exceeds 25 MB limit.",
            )

        ext = PurePosixPath(norm_path).suffix.lower()
        if ext in _BINARY_EXTENSIONS or norm_path.startswith("figures/"):
            if len(raw_bytes) > settings.max_image_size_bytes:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Figure '{norm_path}' exceeds maximum allowed image size.",
                )
            if raw_bytes and detect_magic_format(raw_bytes) is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Unsupported figure contents in '{norm_path}'. Only PNG, JPG, and PDF are allowed.",
                )
        elif ext and ext not in _TEXT_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file extension '{ext}' for '{norm_path}'.",
            )

        files_map[norm_path] = raw_bytes

    result = compile_in_memory(
        main_file=main_file,
        files=files_map,
        latexmk_bin=settings.latexmk_bin,
        timeout_seconds=settings.compile_timeout_seconds,
    )

    pdf_b64 = (
        base64.b64encode(result.pdf_bytes).decode("ascii")
        if result.pdf_bytes is not None
        else None
    )
    synctex_b64 = (
        base64.b64encode(result.synctex_bytes).decode("ascii")
        if result.synctex_bytes is not None
        else None
    )

    return StatelessCompileResponse(
        success=result.success,
        status=result.status,
        summary=result.summary,
        errors=result.errors,
        duration_ms=result.duration_ms,
        pdf_available=result.pdf_bytes is not None,
        pdf_base64=pdf_b64,
        synctex_base64=synctex_b64,
        work_dir_hint=result.work_dir_hint,
    )


@router.post("/synctex", response_model=SyncTexResponse)
def stateless_synctex_lookup(payload: StatelessSyncTexRequest) -> SyncTexResponse:
    """Resolve a PDF click to a source file and line from transient client SyncTeX bytes."""
    try:
        raw_synctex = base64.b64decode(payload.synctex_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid base64 SyncTeX payload.",
        )

    loc = lookup_synctex_location_bytes(
        raw_bytes=raw_synctex,
        page=payload.page,
        x_pt=payload.x,
        y_pt=payload.y,
        project_files=set(payload.project_files),
        default_file=payload.main_file,
        work_dir_hint=payload.work_dir_hint,
    )
    if loc is None:
        return SyncTexResponse(found=False)
    return SyncTexResponse(found=True, file=loc.file, line=loc.line)

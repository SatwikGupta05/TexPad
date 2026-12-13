"""Pydantic request and response schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class ProjectSummary(BaseModel):
    id: str
    name: str
    main_file: str
    last_compile_status: str | None = None
    last_compile_at: str | None = None
    created_at: str
    updated_at: str
    pdf_available: bool = False


class ProjectFileMeta(BaseModel):
    id: str
    project_id: str
    path: str
    kind: Literal["text", "image", "pdf"]
    content_type: str
    size_bytes: int
    created_at: str
    updated_at: str


class ProjectDetail(ProjectSummary):
    files: list[ProjectFileMeta]


class FileContentResponse(BaseModel):
    path: str
    content: str
    updated_at: str


class FileWriteRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=255)
    content: str


class CompileErrorItem(BaseModel):
    file: str
    line: int | None = None
    message: str


class CompileResponse(BaseModel):
    success: bool
    status: Literal["success", "error", "timeout", "unavailable"]
    summary: str
    errors: list[CompileErrorItem] = Field(default_factory=list)
    duration_ms: int
    pdf_available: bool


class ImageUploadResponse(BaseModel):
    file: ProjectFileMeta
    figure_snippet: str


class ImageRenameRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=255)
    new_name: str = Field(..., min_length=1, max_length=120)

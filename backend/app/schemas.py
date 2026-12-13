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


class LocalHealthCheckSchema(BaseModel):
    ok: bool
    message: str
    models: list[str] = Field(default_factory=list)


class AISettingsResponse(BaseModel):
    mode: Literal["cloud", "local"]
    cloud_provider: Literal["openai", "anthropic", "gemini", "tokenrouter"]
    cloud_model: str
    cloud_base_url: str
    has_cloud_key: bool
    local_url: str
    local_model: str
    has_local_token: bool
    local_context_tokens: int
    usage_count: int
    health_check: LocalHealthCheckSchema | None = None


class AISettingsUpdateRequest(BaseModel):
    mode: Literal["cloud", "local"]
    cloud_provider: Literal["openai", "anthropic", "gemini", "tokenrouter"] = "openai"
    cloud_model: str = Field(default="gpt-4o-mini", min_length=1, max_length=120)
    cloud_base_url: str = ""
    cloud_api_key: str | None = None
    clear_cloud_key: bool = False
    local_url: str = ""
    local_model: str = ""
    local_token: str | None = None
    clear_local_token: bool = False
    local_context_tokens: int = Field(default=4096, ge=256, le=200000)


class ExplainErrorRequest(BaseModel):
    file: str = Field(..., min_length=1, max_length=255)
    line: int | None = None
    message: str = Field(..., min_length=1, max_length=4000)


class ExplainErrorResponse(BaseModel):
    explanation: str
    suggested_fix: str
    provider: str
    model: str
    mode: Literal["cloud", "local"]
    usage_count: int
    estimated_input_tokens: int
    context_limit_tokens: int
    reserved_output_tokens: int
    was_trimmed: bool


class AITestKeyRequest(BaseModel):
    cloud_provider: Literal["openai", "anthropic", "gemini", "tokenrouter"]
    cloud_base_url: str = ""
    cloud_api_key: str | None = None


class AITestKeyResponse(BaseModel):
    ok: bool
    message: str
    provider: str


class AIChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AIChatRequest(BaseModel):
    file: str = Field(..., min_length=1, max_length=255)
    instruction: str = Field(..., min_length=1, max_length=4000)
    history: list[AIChatTurn] = Field(default_factory=list)


class AIProposedEditSchema(BaseModel):
    location: str
    target: str
    replacement: str


class AIChatResponse(BaseModel):
    reply: str
    file: str
    edits: list[AIProposedEditSchema] = Field(default_factory=list)
    system_prompt_sent: bool = False
    provider: str
    model: str
    mode: Literal["cloud", "local"]
    usage_count: int
    estimated_input_tokens: int
    context_limit_tokens: int
    was_trimmed: bool


class SyncTexResponse(BaseModel):
    found: bool
    file: str | None = None
    line: int | None = None


class StatelessCompileFile(BaseModel):
    path: str = Field(..., min_length=1, max_length=255)
    content_base64: str


class StatelessCompileRequest(BaseModel):
    main_file: str = Field(default="main.tex", min_length=1, max_length=255)
    files: list[StatelessCompileFile] = Field(..., min_length=1, max_length=200)


class StatelessCompileResponse(BaseModel):
    success: bool
    status: Literal["success", "error", "timeout", "unavailable"]
    summary: str
    errors: list[CompileErrorItem] = Field(default_factory=list)
    duration_ms: int
    pdf_available: bool
    pdf_base64: str | None = None
    synctex_base64: str | None = None
    work_dir_hint: str = ""


class StatelessSyncTexRequest(BaseModel):
    synctex_base64: str = Field(..., min_length=1)
    page: int = Field(..., ge=1)
    x: float
    y: float
    project_files: list[str] = Field(default_factory=list)
    main_file: str = Field(default="main.tex", min_length=1, max_length=255)
    work_dir_hint: str = ""


class StatelessAIConfig(BaseModel):
    mode: Literal["cloud", "local"] = "cloud"
    cloud_provider: Literal["openai", "anthropic", "gemini", "tokenrouter"] = "openai"
    cloud_model: str = Field(default="gpt-4o-mini", min_length=1, max_length=120)
    cloud_base_url: str = ""
    cloud_api_key: str = ""
    local_url: str = ""
    local_model: str = ""
    local_token: str = ""
    local_context_tokens: int = Field(default=4096, ge=256, le=200000)


class StatelessLocalTestRequest(BaseModel):
    local_url: str = Field(..., min_length=1)
    local_token: str = ""


class StatelessExplainErrorRequest(BaseModel):
    file: str = Field(..., min_length=1, max_length=255)
    line: int | None = None
    message: str = Field(..., min_length=1, max_length=4000)
    source_text: str = ""
    ai_config: StatelessAIConfig


class StatelessAIChatRequest(BaseModel):
    file: str = Field(..., min_length=1, max_length=255)
    source_text: str = ""
    project_paths: list[str] = Field(default_factory=list)
    instruction: str = Field(..., min_length=1, max_length=4000)
    history: list[AIChatTurn] = Field(default_factory=list)
    ai_config: StatelessAIConfig

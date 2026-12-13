export type FileKind = "text" | "image" | "pdf";

export interface ProjectSummary {
  id: string;
  name: string;
  main_file: string;
  last_compile_status: string | null;
  last_compile_at: string | null;
  created_at: string;
  updated_at: string;
  pdf_available: boolean;
}

export interface ProjectFileMeta {
  id: string;
  project_id: string;
  path: string;
  kind: FileKind;
  content_type: string;
  size_bytes: number;
  created_at: string;
  updated_at: string;
}

export interface ProjectDetail extends ProjectSummary {
  files: ProjectFileMeta[];
}

export interface FileContentResponse {
  path: string;
  content: string;
  updated_at: string;
}

export interface CompileErrorItem {
  file: string;
  line: number | null;
  message: string;
}

export interface CompileResponse {
  success: boolean;
  status: "success" | "error" | "timeout" | "unavailable";
  summary: string;
  errors: CompileErrorItem[];
  duration_ms: number;
  pdf_available: boolean;
}

export interface ImageUploadResponse {
  file: ProjectFileMeta;
  figure_snippet: string;
}

export type AIMode = "cloud" | "local";
export type CloudProvider = "openai" | "anthropic" | "gemini" | "tokenrouter";

export interface LocalHealthCheck {
  ok: boolean;
  message: string;
  models: string[];
}

export interface AISettings {
  mode: AIMode;
  cloud_provider: CloudProvider;
  cloud_model: string;
  cloud_base_url: string;
  has_cloud_key: boolean;
  local_url: string;
  local_model: string;
  has_local_token: boolean;
  local_context_tokens: number;
  usage_count: number;
  health_check: LocalHealthCheck | null;
}

export interface AISettingsUpdatePayload {
  mode: AIMode;
  cloud_provider: CloudProvider;
  cloud_model: string;
  cloud_base_url?: string;
  cloud_api_key?: string;
  clear_cloud_key?: boolean;
  local_url: string;
  local_model: string;
  local_token?: string;
  clear_local_token?: boolean;
  local_context_tokens: number;
}

export interface ExplainErrorPayload {
  file: string;
  line: number | null;
  message: string;
}

export interface ExplainErrorResponse {
  explanation: string;
  suggested_fix: string;
  provider: string;
  model: string;
  mode: AIMode;
  usage_count: number;
  estimated_input_tokens: number;
  context_limit_tokens: number;
  reserved_output_tokens: number;
  was_trimmed: boolean;
}

export interface AITestKeyPayload {
  cloud_provider: CloudProvider;
  cloud_base_url?: string;
  cloud_api_key?: string;
}

export interface AITestKeyResponse {
  ok: boolean;
  message: string;
  provider: string;
}

export interface AIChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface AIChatPayload {
  file: string;
  instruction: string;
  history: AIChatTurn[];
}

export interface AIProposedEdit {
  location: string;
  target: string;
  replacement: string;
}

export interface AIChatResponse {
  reply: string;
  file: string;
  edits: AIProposedEdit[];
  system_prompt_sent: boolean;
  provider: string;
  model: string;
  mode: AIMode;
  usage_count: number;
  estimated_input_tokens: number;
  context_limit_tokens: number;
  was_trimmed: boolean;
}

export interface SyncTexResponse {
  found: boolean;
  file: string | null;
  line: number | null;
}

export interface StatelessCompileFile {
  path: string;
  content_base64: string;
}

export interface StatelessCompileResponse extends CompileResponse {
  pdf_base64: string | null;
  synctex_base64: string | null;
  work_dir_hint: string;
}

export interface StatelessAIConfig {
  mode: AIMode;
  cloud_provider: CloudProvider;
  cloud_model: string;
  cloud_base_url: string;
  cloud_api_key: string;
  local_url: string;
  local_model: string;
  local_token: string;
  local_context_tokens: number;
}

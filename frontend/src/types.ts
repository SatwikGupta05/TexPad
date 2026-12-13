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

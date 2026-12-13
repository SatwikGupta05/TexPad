import {
  buildFigureSnippet as buildLocalFigureSnippet,
  buildLocalCompilePayload,
  createLocalProject,
  deleteLocalProject,
  deleteLocalProjectFile,
  getLocalCompiledOutput,
  getLocalProject,
  getStoredAIConfig,
  incrementLocalAIUsage,
  listLocalProjects,
  readLocalFigureBlob,
  readLocalTextFile,
  renameLocalImage,
  saveLocalAIConfig,
  saveLocalCompileOutput,
  toPublicAISettings,
  uploadLocalImage,
  writeLocalTextFile
} from "./localStore";
import type {
  AIChatPayload,
  AIChatResponse,
  AISettings,
  AISettingsUpdatePayload,
  AITestKeyPayload,
  AITestKeyResponse,
  CompileResponse,
  ExplainErrorPayload,
  ExplainErrorResponse,
  FileContentResponse,
  ImageUploadResponse,
  LocalHealthCheck,
  ProjectDetail,
  ProjectFileMeta,
  ProjectSummary,
  StatelessCompileResponse,
  SyncTexResponse
} from "./types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) {
        message = payload.detail;
      }
    } catch {
      // Ignore non-JSON error bodies
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export async function listProjects(): Promise<ProjectSummary[]> {
  return listLocalProjects();
}

export async function createProject(name: string): Promise<ProjectDetail> {
  return createLocalProject(name);
}

export async function getProject(projectId: string): Promise<ProjectDetail> {
  return getLocalProject(projectId);
}

export async function deleteProject(projectId: string): Promise<void> {
  return deleteLocalProject(projectId);
}

export async function readTextFile(
  projectId: string,
  path: string
): Promise<FileContentResponse> {
  return readLocalTextFile(projectId, path);
}

export async function writeTextFile(
  projectId: string,
  path: string,
  content: string
): Promise<ProjectFileMeta> {
  return writeLocalTextFile(projectId, path, content);
}

export async function deleteProjectFile(
  projectId: string,
  path: string
): Promise<void> {
  return deleteLocalProjectFile(projectId, path);
}

export async function uploadImage(
  projectId: string,
  file: File
): Promise<ImageUploadResponse> {
  return uploadLocalImage(projectId, file);
}

export async function renameImage(
  projectId: string,
  path: string,
  newName: string
): Promise<ProjectFileMeta> {
  return renameLocalImage(projectId, path, newName);
}

export async function deleteImage(
  projectId: string,
  path: string
): Promise<void> {
  return deleteLocalProjectFile(projectId, path);
}

export async function compileProject(projectId: string): Promise<CompileResponse> {
  const { main_file, files } = await buildLocalCompilePayload(projectId);
  const res = await requestJson<StatelessCompileResponse>("/api/compile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ main_file, files })
  });
  await saveLocalCompileOutput(projectId, res);
  return {
    success: res.success,
    status: res.status,
    summary: res.summary,
    errors: res.errors,
    duration_ms: res.duration_ms,
    pdf_available: res.pdf_available
  };
}

export async function getCompiledPdfBytes(
  projectId: string
): Promise<Uint8Array | null> {
  const cached = await getLocalCompiledOutput(projectId);
  return cached ? cached.pdfBytes : null;
}

export async function getFigureBlob(
  projectId: string,
  path: string
): Promise<Blob | null> {
  return readLocalFigureBlob(projectId, path);
}

export async function lookupSyncTex(
  projectId: string,
  page: number,
  x: number,
  y: number
): Promise<SyncTexResponse> {
  const [cached, detail] = await Promise.all([
    getLocalCompiledOutput(projectId),
    getLocalProject(projectId)
  ]);
  if (!cached || !cached.synctexBase64) {
    return { found: false, file: null, line: null };
  }
  return requestJson<SyncTexResponse>("/api/synctex", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      synctex_base64: cached.synctexBase64,
      page,
      x,
      y,
      project_files: detail.files.map((f) => f.path),
      main_file: detail.main_file,
      work_dir_hint: cached.workDirHint
    })
  });
}

export function buildFigureSnippet(relativePath: string): string {
  return buildLocalFigureSnippet(relativePath);
}

export async function getAISettings(): Promise<AISettings> {
  return toPublicAISettings(getStoredAIConfig());
}

export async function updateAISettings(
  payload: AISettingsUpdatePayload
): Promise<AISettings> {
  const saved = saveLocalAIConfig(payload);
  let healthCheck: LocalHealthCheck | null = null;
  if (payload.mode === "local" && saved.config.local_url) {
    healthCheck = await requestJson<LocalHealthCheck>("/api/ai/test-local", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        local_url: saved.config.local_url,
        local_token: saved.config.local_token
      })
    });
  }
  return toPublicAISettings(saved.config, healthCheck);
}

export async function testCloudKey(
  payload: AITestKeyPayload
): Promise<AITestKeyResponse> {
  const stored = getStoredAIConfig();
  const candidateKey = (payload.cloud_api_key || "").trim() || stored.cloud_api_key;
  if (!candidateKey) {
    throw new Error("Enter an API key first to test.");
  }
  return requestJson<AITestKeyResponse>("/api/ai/test-key", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      cloud_provider: payload.cloud_provider,
      cloud_base_url: payload.cloud_base_url ?? stored.cloud_base_url,
      cloud_api_key: candidateKey
    })
  });
}

export async function explainCompileError(
  projectId: string,
  payload: ExplainErrorPayload
): Promise<ExplainErrorResponse> {
  const aiConfig = getStoredAIConfig();
  let sourceText = "";
  try {
    sourceText = (await readLocalTextFile(projectId, payload.file)).content;
  } catch {
    sourceText = "";
  }
  const res = await requestJson<ExplainErrorResponse>("/api/ai/explain-error", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      file: payload.file,
      line: payload.line,
      message: payload.message,
      source_text: sourceText,
      ai_config: aiConfig
    })
  });
  const usageCount = incrementLocalAIUsage();
  return { ...res, usage_count: usageCount };
}

export async function sendAIChat(
  projectId: string,
  payload: AIChatPayload
): Promise<AIChatResponse> {
  const aiConfig = getStoredAIConfig();
  const [fileResp, detail] = await Promise.all([
    readLocalTextFile(projectId, payload.file),
    getLocalProject(projectId)
  ]);
  const res = await requestJson<AIChatResponse>("/api/ai/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      file: payload.file,
      source_text: fileResp.content,
      project_paths: detail.files.map((f) => f.path),
      instruction: payload.instruction,
      history: payload.history,
      ai_config: aiConfig
    })
  });
  const usageCount = incrementLocalAIUsage();
  return { ...res, usage_count: usageCount };
}

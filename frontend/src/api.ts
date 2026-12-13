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
  ProjectDetail,
  ProjectFileMeta,
  ProjectSummary,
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
  return requestJson<ProjectSummary[]>("/api/projects");
}

export async function createProject(name: string): Promise<ProjectDetail> {
  return requestJson<ProjectDetail>("/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name })
  });
}

export async function getProject(projectId: string): Promise<ProjectDetail> {
  return requestJson<ProjectDetail>(`/api/projects/${encodeURIComponent(projectId)}`);
}

export async function deleteProject(projectId: string): Promise<void> {
  const response = await fetch(`/api/projects/${encodeURIComponent(projectId)}`, {
    method: "DELETE"
  });
  if (!response.ok) {
    throw new Error(`Failed to delete project (${response.status})`);
  }
}

export async function readTextFile(
  projectId: string,
  path: string
): Promise<FileContentResponse> {
  return requestJson<FileContentResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/files/content?path=${encodeURIComponent(path)}`
  );
}

export async function writeTextFile(
  projectId: string,
  path: string,
  content: string
): Promise<ProjectFileMeta> {
  return requestJson<ProjectFileMeta>(
    `/api/projects/${encodeURIComponent(projectId)}/files/content`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path, content })
    }
  );
}

export async function deleteProjectFile(
  projectId: string,
  path: string
): Promise<void> {
  const response = await fetch(
    `/api/projects/${encodeURIComponent(projectId)}/files?path=${encodeURIComponent(path)}`,
    { method: "DELETE" }
  );
  if (!response.ok) {
    let message = `Failed to delete file (${response.status})`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) message = payload.detail;
    } catch {
      // Ignore
    }
    throw new Error(message);
  }
}

export async function uploadImage(
  projectId: string,
  file: File
): Promise<ImageUploadResponse> {
  const formData = new FormData();
  formData.append("file", file);
  return requestJson<ImageUploadResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/images`,
    {
      method: "POST",
      body: formData
    }
  );
}

export async function renameImage(
  projectId: string,
  path: string,
  newName: string
): Promise<ProjectFileMeta> {
  return requestJson<ProjectFileMeta>(
    `/api/projects/${encodeURIComponent(projectId)}/images`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path, new_name: newName })
    }
  );
}

export async function deleteImage(
  projectId: string,
  path: string
): Promise<void> {
  const response = await fetch(
    `/api/projects/${encodeURIComponent(projectId)}/images?path=${encodeURIComponent(path)}`,
    { method: "DELETE" }
  );
  if (!response.ok) {
    let message = `Failed to delete image (${response.status})`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) message = payload.detail;
    } catch {
      // Ignore
    }
    throw new Error(message);
  }
}

export async function compileProject(projectId: string): Promise<CompileResponse> {
  return requestJson<CompileResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/compile`,
    { method: "POST" }
  );
}

export async function getAISettings(): Promise<AISettings> {
  return requestJson<AISettings>("/api/ai/settings");
}

export async function updateAISettings(
  payload: AISettingsUpdatePayload
): Promise<AISettings> {
  return requestJson<AISettings>("/api/ai/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
}

export async function explainCompileError(
  projectId: string,
  payload: ExplainErrorPayload
): Promise<ExplainErrorResponse> {
  return requestJson<ExplainErrorResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/ai/explain-error`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }
  );
}

export async function testCloudKey(
  payload: AITestKeyPayload
): Promise<AITestKeyResponse> {
  return requestJson<AITestKeyResponse>("/api/ai/test-key", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
}

export async function sendAIChat(
  projectId: string,
  payload: AIChatPayload
): Promise<AIChatResponse> {
  return requestJson<AIChatResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/ai/chat`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }
  );
}

export async function lookupSyncTex(
  projectId: string,
  page: number,
  x: number,
  y: number
): Promise<SyncTexResponse> {
  return requestJson<SyncTexResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/synctex?page=${page}&x=${x.toFixed(2)}&y=${y.toFixed(2)}`
  );
}

export function rawFileUrl(projectId: string, path: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/files/raw?path=${encodeURIComponent(path)}`;
}

export function compiledPdfUrl(
  projectId: string,
  cacheBust: number,
  download = false
): string {
  const base = `/api/projects/${encodeURIComponent(projectId)}/pdf?v=${cacheBust}`;
  return download ? `${base}&download=1` : base;
}

export function buildFigureSnippet(relativePath: string): string {
  const fileName = relativePath.split("/").pop() || "figure";
  const stem = fileName.replace(/\.[^.]+$/, "");
  const caption = stem.replace(/[_-]+/g, " ").trim() || "Figure caption";
  const label = stem.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "figure";
  return [
    "\\begin{figure}[htbp]",
    "    \\centering",
    `    \\includegraphics[width=0.8\\linewidth]{${relativePath}}`,
    `    \\caption{${caption}}`,
    `    \\label{fig:${label}}`,
    "\\end{figure}"
  ].join("\n");
}

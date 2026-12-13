import type {
  AISettings,
  AISettingsUpdatePayload,
  CloudProvider,
  FileContentResponse,
  ImageUploadResponse,
  LocalHealthCheck,
  ProjectDetail,
  ProjectFileMeta,
  ProjectSummary,
  StatelessAIConfig,
  StatelessCompileFile,
  StatelessCompileResponse
} from "./types";

const DB_NAME = "texpad_local_v1";
const DB_VERSION = 1;
const STORE_PROJECTS = "projects";
const STORE_FILES = "project_files";
const STORE_COMPILED = "compiled_outputs";

const AI_CONFIG_KEY = "texpad.aiConfig.v1";
const AI_USAGE_KEY = "texpad.aiUsageCount.v1";
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;

interface StoredFileRecord extends ProjectFileMeta {
  key: string;
  text?: string;
  binary?: ArrayBuffer;
}

interface StoredCompiledRecord {
  project_id: string;
  pdf_bytes: ArrayBuffer | null;
  synctex_base64: string;
  work_dir_hint: string;
}

function nowIso(): string {
  return new Date().toISOString();
}

function generateId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID().replace(/-/g, "");
  }
  return `${Date.now().toString(16)}${Math.random().toString(16).slice(2, 14)}`;
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_PROJECTS)) {
        db.createObjectStore(STORE_PROJECTS, { keyPath: "id" });
      }
      if (!db.objectStoreNames.contains(STORE_FILES)) {
        const filesStore = db.createObjectStore(STORE_FILES, { keyPath: "key" });
        filesStore.createIndex("by_project", "project_id", { unique: false });
      }
      if (!db.objectStoreNames.contains(STORE_COMPILED)) {
        db.createObjectStore(STORE_COMPILED, { keyPath: "project_id" });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () =>
      reject(req.error ?? new Error("Failed to open local browser storage."));
  });
}

function idbReq<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error ?? new Error("IndexedDB request failed."));
  });
}

function txDone(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error ?? new Error("IndexedDB transaction failed."));
    tx.onabort = () => reject(tx.error ?? new Error("IndexedDB transaction aborted."));
  });
}

export function defaultMainTex(projectName: string): string {
  const safeTitle =
    projectName.replace(/[{}]/g, "").trim() || "Untitled Document";
  return `\\documentclass[11pt]{article}
\\usepackage[utf8]{inputenc}
\\usepackage[T1]{fontenc}
\\usepackage[margin=1in]{geometry}
\\usepackage{graphicx}
\\graphicspath{{figures/}}
\\usepackage{amsmath, amssymb}
\\usepackage{hyperref}

\\title{${safeTitle}}
\\author{Author Name}
\\date{\\today}

\\begin{document}

\\maketitle

\\begin{abstract}
A concise summary of your document goes here. Edit \\texttt{main.tex} and click \\textbf{Compile} to generate a PDF preview.
\\end{abstract}

\\section{Introduction}
Welcome to your new LaTeX project. You can write mathematics inline such as $E = mc^2$, or as a displayed equation:
\\begin{equation}
    \\int_0^\\infty e^{-x^2}\\,dx = \\frac{\\sqrt{\\pi}}{2}.
\\end{equation}

To reference a figure uploaded into \\texttt{figures/}, use the insert helper in the file tree or add a \\texttt{figure} environment. For citations, see \\cite{sample2026}.

\\begin{thebibliography}{9}
\\bibitem{sample2026}
Example Author,
\\textit{Starter Bibliography Stub},
2026.
\\end{thebibliography}

\\end{document}
`;
}

export function normalizeRelativePath(rawPath: string): string {
  const cleaned = rawPath.replace(/\\/g, "/").trim().replace(/^\.\//, "");
  if (!cleaned || cleaned.includes("\0") || cleaned.startsWith("/") || /^[a-zA-Z]:/.test(cleaned)) {
    throw new Error("Invalid relative file path.");
  }
  if (cleaned.endsWith("/")) {
    throw new Error("Invalid file path.");
  }
  const parts = cleaned.split("/").filter(Boolean);
  if (parts.some((p) => p === "." || p === "..") || parts[0] === ".compiled") {
    throw new Error("Path traversal segments are not allowed.");
  }
  return parts.join("/");
}

function fileKey(projectId: string, path: string): string {
  return `${projectId}:${path}`;
}

export function buildFigureSnippet(relativePath: string): string {
  const fileName = relativePath.split("/").pop() || relativePath;
  const stem = fileName.includes(".")
    ? fileName.slice(0, fileName.lastIndexOf("."))
    : fileName;
  const captionText = stem.replace(/[_-]+/g, " ").trim() || "Figure caption";
  const labelSlug =
    stem
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "-")
      .replace(/^-+|-+$/g, "") || "figure";
  return [
    "\\begin{figure}[htbp]",
    "    \\centering",
    `    \\includegraphics[width=0.8\\linewidth]{${relativePath}}`,
    `    \\caption{${captionText}}`,
    `    \\label{fig:${labelSlug}}`,
    "\\end{figure}"
  ].join("\n");
}

function detectMagicFormat(bytes: Uint8Array): "png" | "jpg" | "pdf" | null {
  if (
    bytes.length >= 8 &&
    bytes[0] === 0x89 &&
    bytes[1] === 0x50 &&
    bytes[2] === 0x4e &&
    bytes[3] === 0x47 &&
    bytes[4] === 0x0d &&
    bytes[5] === 0x0a &&
    bytes[6] === 0x1a &&
    bytes[7] === 0x0a
  ) {
    return "png";
  }
  if (
    bytes.length >= 3 &&
    bytes[0] === 0xff &&
    bytes[1] === 0xd8 &&
    bytes[2] === 0xff
  ) {
    return "jpg";
  }
  if (
    bytes.length >= 5 &&
    bytes[0] === 0x25 &&
    bytes[1] === 0x50 &&
    bytes[2] === 0x44 &&
    bytes[3] === 0x46 &&
    bytes[4] === 0x2d
  ) {
    return "pdf";
  }
  return null;
}

function sanitizeStem(rawStem: string, fallback: string): string {
  const cleaned = rawStem
    .replace(/[^A-Za-z0-9_-]+/g, "_")
    .replace(/_+/g, "_")
    .replace(/^[_-]+|[_-]+$/g, "")
    .slice(0, 80);
  return cleaned || fallback;
}

export function bytesToBase64(bytes: Uint8Array): string {
  const chunkSize = 0x8000;
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunkSize) {
    const slice = bytes.subarray(i, i + chunkSize);
    binary += String.fromCharCode(...slice);
  }
  return btoa(binary);
}

export function base64ToBytes(b64: string): Uint8Array {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

function stripFileRecord(rec: StoredFileRecord): ProjectFileMeta {
  return {
    id: rec.id,
    project_id: rec.project_id,
    path: rec.path,
    kind: rec.kind,
    content_type: rec.content_type,
    size_bytes: rec.size_bytes,
    created_at: rec.created_at,
    updated_at: rec.updated_at
  };
}

export async function listLocalProjects(): Promise<ProjectSummary[]> {
  const db = await openDb();
  try {
    const tx = db.transaction(STORE_PROJECTS, "readonly");
    const items = await idbReq<ProjectSummary[]>(
      tx.objectStore(STORE_PROJECTS).getAll()
    );
    await txDone(tx);
    return items.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  } finally {
    db.close();
  }
}

export async function createLocalProject(name: string): Promise<ProjectDetail> {
  const trimmed = name.trim();
  if (!trimmed) {
    throw new Error("Project name cannot be blank.");
  }

  const projectId = generateId();
  const now = nowIso();
  const mainFile = "main.tex";
  const starter = defaultMainTex(trimmed);
  const byteLen = new TextEncoder().encode(starter).byteLength;

  const project: ProjectSummary = {
    id: projectId,
    name: trimmed,
    main_file: mainFile,
    last_compile_status: null,
    last_compile_at: null,
    created_at: now,
    updated_at: now,
    pdf_available: false
  };

  const mainRecord: StoredFileRecord = {
    key: fileKey(projectId, mainFile),
    id: generateId(),
    project_id: projectId,
    path: mainFile,
    kind: "text",
    content_type: "application/x-tex",
    size_bytes: byteLen,
    text: starter,
    created_at: now,
    updated_at: now
  };

  const db = await openDb();
  try {
    const tx = db.transaction([STORE_PROJECTS, STORE_FILES], "readwrite");
    tx.objectStore(STORE_PROJECTS).put(project);
    tx.objectStore(STORE_FILES).put(mainRecord);
    await txDone(tx);
  } finally {
    db.close();
  }

  return {
    ...project,
    files: [stripFileRecord(mainRecord)]
  };
}

export async function getLocalProject(projectId: string): Promise<ProjectDetail> {
  const db = await openDb();
  try {
    const tx = db.transaction([STORE_PROJECTS, STORE_FILES], "readonly");
    const project = await idbReq<ProjectSummary | undefined>(
      tx.objectStore(STORE_PROJECTS).get(projectId)
    );
    if (!project) {
      throw new Error("Project not found on this device.");
    }
    const index = tx.objectStore(STORE_FILES).index("by_project");
    const files = await idbReq<StoredFileRecord[]>(index.getAll(projectId));
    await txDone(tx);

    files.sort((a, b) => a.path.localeCompare(b.path));
    return {
      ...project,
      files: files.map(stripFileRecord)
    };
  } finally {
    db.close();
  }
}

export async function deleteLocalProject(projectId: string): Promise<void> {
  const db = await openDb();
  try {
    const tx = db.transaction(
      [STORE_PROJECTS, STORE_FILES, STORE_COMPILED],
      "readwrite"
    );
    const filesStore = tx.objectStore(STORE_FILES);
    const index = filesStore.index("by_project");
    const keys = await idbReq<IDBValidKey[]>(index.getAllKeys(projectId));
    for (const k of keys) {
      filesStore.delete(k);
    }
    tx.objectStore(STORE_PROJECTS).delete(projectId);
    tx.objectStore(STORE_COMPILED).delete(projectId);
    await txDone(tx);
  } finally {
    db.close();
  }
}

export async function readLocalTextFile(
  projectId: string,
  path: string
): Promise<FileContentResponse> {
  const normPath = normalizeRelativePath(path);
  const db = await openDb();
  try {
    const tx = db.transaction(STORE_FILES, "readonly");
    const rec = await idbReq<StoredFileRecord | undefined>(
      tx.objectStore(STORE_FILES).get(fileKey(projectId, normPath))
    );
    await txDone(tx);
    if (!rec || rec.kind !== "text") {
      throw new Error(`File '${normPath}' not found.`);
    }
    return {
      path: rec.path,
      content: rec.text ?? "",
      updated_at: rec.updated_at
    };
  } finally {
    db.close();
  }
}

export async function writeLocalTextFile(
  projectId: string,
  path: string,
  content: string
): Promise<ProjectFileMeta> {
  const normPath = normalizeRelativePath(path);
  const now = nowIso();
  const sizeBytes = new TextEncoder().encode(content).byteLength;

  const db = await openDb();
  try {
    const tx = db.transaction([STORE_PROJECTS, STORE_FILES], "readwrite");
    const projectsStore = tx.objectStore(STORE_PROJECTS);
    const filesStore = tx.objectStore(STORE_FILES);

    const project = await idbReq<ProjectSummary | undefined>(
      projectsStore.get(projectId)
    );
    if (!project) {
      throw new Error("Project not found.");
    }

    const existing = await idbReq<StoredFileRecord | undefined>(
      filesStore.get(fileKey(projectId, normPath))
    );
    const nextRec: StoredFileRecord = {
      key: fileKey(projectId, normPath),
      id: existing?.id ?? generateId(),
      project_id: projectId,
      path: normPath,
      kind: "text",
      content_type: normPath.endsWith(".bib") ? "text/plain" : "application/x-tex",
      size_bytes: sizeBytes,
      text: content,
      created_at: existing?.created_at ?? now,
      updated_at: now
    };
    filesStore.put(nextRec);
    projectsStore.put({ ...project, updated_at: now });
    await txDone(tx);
    return stripFileRecord(nextRec);
  } finally {
    db.close();
  }
}

export async function deleteLocalProjectFile(
  projectId: string,
  path: string
): Promise<void> {
  const normPath = normalizeRelativePath(path);
  const db = await openDb();
  try {
    const tx = db.transaction([STORE_PROJECTS, STORE_FILES], "readwrite");
    const project = await idbReq<ProjectSummary | undefined>(
      tx.objectStore(STORE_PROJECTS).get(projectId)
    );
    if (!project) {
      throw new Error("Project not found.");
    }
    if (normPath === project.main_file) {
      throw new Error("Cannot delete the main project file.");
    }
    tx.objectStore(STORE_FILES).delete(fileKey(projectId, normPath));
    tx.objectStore(STORE_PROJECTS).put({ ...project, updated_at: nowIso() });
    await txDone(tx);
  } finally {
    db.close();
  }
}

export async function uploadLocalImage(
  projectId: string,
  file: File
): Promise<ImageUploadResponse> {
  const buf = await file.arrayBuffer();
  const bytes = new Uint8Array(buf);
  if (bytes.byteLength === 0) {
    throw new Error("Uploaded file is empty.");
  }
  if (bytes.byteLength > MAX_IMAGE_BYTES) {
    throw new Error("Image exceeds the 10 MB upload limit.");
  }

  const detected = detectMagicFormat(bytes);
  if (!detected) {
    throw new Error("Unsupported file contents. Only PNG, JPG, and PDF are accepted.");
  }

  const ext = detected === "png" ? ".png" : detected === "jpg" ? ".jpg" : ".pdf";
  const contentType =
    detected === "png"
      ? "image/png"
      : detected === "jpg"
      ? "image/jpeg"
      : "application/pdf";
  const kind = detected === "pdf" ? "pdf" : "image";

  const leaf = file.name.replace(/\\/g, "/").split("/").pop()?.trim() || "figure";
  const rawStem = leaf.includes(".") ? leaf.slice(0, leaf.lastIndexOf(".")) : leaf;
  const cleanStem = sanitizeStem(rawStem, "figure");

  const now = nowIso();
  const db = await openDb();
  try {
    const tx = db.transaction([STORE_PROJECTS, STORE_FILES], "readwrite");
    const projectsStore = tx.objectStore(STORE_PROJECTS);
    const filesStore = tx.objectStore(STORE_FILES);

    const project = await idbReq<ProjectSummary | undefined>(
      projectsStore.get(projectId)
    );
    if (!project) {
      throw new Error("Project not found.");
    }
    const existingList = await idbReq<StoredFileRecord[]>(
      filesStore.index("by_project").getAll(projectId)
    );
    const existingPaths = new Set(existingList.map((f) => f.path));

    let relPath = `figures/${cleanStem}${ext}`;
    let counter = 1;
    while (existingPaths.has(relPath)) {
      relPath = `figures/${cleanStem}_${counter}${ext}`;
      counter++;
    }

    const record: StoredFileRecord = {
      key: fileKey(projectId, relPath),
      id: generateId(),
      project_id: projectId,
      path: relPath,
      kind,
      content_type: contentType,
      size_bytes: bytes.byteLength,
      binary: buf,
      created_at: now,
      updated_at: now
    };
    filesStore.put(record);
    projectsStore.put({ ...project, updated_at: now });
    await txDone(tx);

    return {
      file: stripFileRecord(record),
      figure_snippet: buildFigureSnippet(relPath)
    };
  } finally {
    db.close();
  }
}

export async function renameLocalImage(
  projectId: string,
  currentPath: string,
  newName: string
): Promise<ProjectFileMeta> {
  const oldPath = normalizeRelativePath(currentPath);
  if (!oldPath.startsWith("figures/")) {
    throw new Error("Image path must be under figures/.");
  }
  const oldExtIdx = oldPath.lastIndexOf(".");
  if (oldExtIdx === -1) {
    throw new Error("Current figure has no file extension.");
  }
  const currentExt = oldPath.slice(oldExtIdx).toLowerCase();

  const leaf = newName.replace(/\\/g, "/").split("/").pop()?.trim() || "";
  if (!leaf) {
    throw new Error("New image name cannot be blank.");
  }
  const knownExts = [".png", ".jpg", ".jpeg", ".pdf"];
  const dotIdx = leaf.lastIndexOf(".");
  const candidateSuffix = dotIdx !== -1 ? leaf.slice(dotIdx).toLowerCase() : "";
  const stemInput = knownExts.includes(candidateSuffix)
    ? leaf.slice(0, dotIdx)
    : leaf;
  const cleanStem = sanitizeStem(stemInput, "");
  if (!cleanStem) {
    throw new Error("New image name must contain letters or digits.");
  }
  const newPath = `figures/${cleanStem}${currentExt}`;
  const now = nowIso();

  const db = await openDb();
  try {
    const tx = db.transaction([STORE_PROJECTS, STORE_FILES], "readwrite");
    const projectsStore = tx.objectStore(STORE_PROJECTS);
    const filesStore = tx.objectStore(STORE_FILES);
    const project = await idbReq<ProjectSummary | undefined>(
      projectsStore.get(projectId)
    );
    if (!project) {
      throw new Error("Project not found.");
    }
    const existing = await idbReq<StoredFileRecord | undefined>(
      filesStore.get(fileKey(projectId, oldPath))
    );
    if (!existing) {
      throw new Error("Image not found.");
    }
    if (newPath === oldPath) {
      return stripFileRecord(existing);
    }
    const conflict = await idbReq<StoredFileRecord | undefined>(
      filesStore.get(fileKey(projectId, newPath))
    );
    if (conflict) {
      throw new Error(`A figure named '${newPath}' already exists.`);
    }

    const updatedRec: StoredFileRecord = {
      ...existing,
      key: fileKey(projectId, newPath),
      path: newPath,
      updated_at: now
    };
    filesStore.delete(existing.key);
    filesStore.put(updatedRec);
    projectsStore.put({ ...project, updated_at: now });
    await txDone(tx);
    return stripFileRecord(updatedRec);
  } finally {
    db.close();
  }
}

export async function readLocalFigureBlob(
  projectId: string,
  path: string
): Promise<Blob | null> {
  const normPath = normalizeRelativePath(path);
  const db = await openDb();
  try {
    const tx = db.transaction(STORE_FILES, "readonly");
    const rec = await idbReq<StoredFileRecord | undefined>(
      tx.objectStore(STORE_FILES).get(fileKey(projectId, normPath))
    );
    await txDone(tx);
    if (!rec || !rec.binary) return null;
    return new Blob([rec.binary], { type: rec.content_type });
  } finally {
    db.close();
  }
}

export async function buildLocalCompilePayload(projectId: string): Promise<{
  main_file: string;
  files: StatelessCompileFile[];
  project_paths: string[];
}> {
  const db = await openDb();
  try {
    const tx = db.transaction([STORE_PROJECTS, STORE_FILES], "readonly");
    const project = await idbReq<ProjectSummary | undefined>(
      tx.objectStore(STORE_PROJECTS).get(projectId)
    );
    if (!project) {
      throw new Error("Project not found.");
    }
    const records = await idbReq<StoredFileRecord[]>(
      tx.objectStore(STORE_FILES).index("by_project").getAll(projectId)
    );
    await txDone(tx);

    const encoder = new TextEncoder();
    const files: StatelessCompileFile[] = records.map((rec) => {
      const rawBytes =
        rec.kind === "text"
          ? encoder.encode(rec.text ?? "")
          : new Uint8Array(rec.binary ?? new ArrayBuffer(0));
      return {
        path: rec.path,
        content_base64: bytesToBase64(rawBytes)
      };
    });

    return {
      main_file: project.main_file,
      files,
      project_paths: records.map((r) => r.path)
    };
  } finally {
    db.close();
  }
}

export async function saveLocalCompileOutput(
  projectId: string,
  res: StatelessCompileResponse
): Promise<void> {
  const now = nowIso();
  const db = await openDb();
  try {
    const tx = db.transaction([STORE_PROJECTS, STORE_COMPILED], "readwrite");
    const projectsStore = tx.objectStore(STORE_PROJECTS);
    const compiledStore = tx.objectStore(STORE_COMPILED);

    const project = await idbReq<ProjectSummary | undefined>(
      projectsStore.get(projectId)
    );
    if (!project) return;

    let pdfAvailable = project.pdf_available;
    if (res.success && res.pdf_base64) {
      const pdfBytes = base64ToBytes(res.pdf_base64);
      const buffer = pdfBytes.buffer.slice(
        pdfBytes.byteOffset,
        pdfBytes.byteOffset + pdfBytes.byteLength
      ) as ArrayBuffer;
      compiledStore.put({
        project_id: projectId,
        pdf_bytes: buffer,
        synctex_base64: res.synctex_base64 ?? "",
        work_dir_hint: res.work_dir_hint ?? ""
      } satisfies StoredCompiledRecord);
      pdfAvailable = true;
    }

    projectsStore.put({
      ...project,
      last_compile_status: res.status,
      last_compile_at: now,
      updated_at: now,
      pdf_available: pdfAvailable
    });
    await txDone(tx);
  } finally {
    db.close();
  }
}

export async function getLocalCompiledOutput(projectId: string): Promise<{
  pdfBytes: Uint8Array;
  synctexBase64: string;
  workDirHint: string;
} | null> {
  const db = await openDb();
  try {
    const tx = db.transaction(STORE_COMPILED, "readonly");
    const rec = await idbReq<StoredCompiledRecord | undefined>(
      tx.objectStore(STORE_COMPILED).get(projectId)
    );
    await txDone(tx);
    if (!rec || !rec.pdf_bytes) return null;
    return {
      pdfBytes: new Uint8Array(rec.pdf_bytes),
      synctexBase64: rec.synctex_base64,
      workDirHint: rec.work_dir_hint
    };
  } finally {
    db.close();
  }
}

const DEFAULT_AI_CONFIG: StatelessAIConfig = {
  mode: "cloud",
  cloud_provider: "openai",
  cloud_model: "gpt-4o-mini",
  cloud_base_url: "https://api.tokenrouter.io/v1",
  cloud_api_key: "",
  local_url: "",
  local_model: "",
  local_token: "",
  local_context_tokens: 4096
};

export function getStoredAIConfig(): StatelessAIConfig {
  try {
    const raw = localStorage.getItem(AI_CONFIG_KEY);
    if (!raw) return { ...DEFAULT_AI_CONFIG };
    const parsed = JSON.parse(raw) as Partial<StatelessAIConfig>;
    const validProviders: CloudProvider[] = [
      "openai",
      "anthropic",
      "gemini",
      "tokenrouter"
    ];
    const provider = validProviders.includes(parsed.cloud_provider as CloudProvider)
      ? (parsed.cloud_provider as CloudProvider)
      : "openai";
    return {
      mode: parsed.mode === "local" ? "local" : "cloud",
      cloud_provider: provider,
      cloud_model: parsed.cloud_model || "gpt-4o-mini",
      cloud_base_url:
        parsed.cloud_base_url || "https://api.tokenrouter.io/v1",
      cloud_api_key: parsed.cloud_api_key || "",
      local_url: parsed.local_url || "",
      local_model: parsed.local_model || "",
      local_token: parsed.local_token || "",
      local_context_tokens: Number(parsed.local_context_tokens) || 4096
    };
  } catch {
    return { ...DEFAULT_AI_CONFIG };
  }
}

export function getLocalAIUsageCount(): number {
  const n = Number(localStorage.getItem(AI_USAGE_KEY) || "0");
  return Number.isFinite(n) && n >= 0 ? n : 0;
}

export function incrementLocalAIUsage(): number {
  const next = getLocalAIUsageCount() + 1;
  localStorage.setItem(AI_USAGE_KEY, String(next));
  return next;
}

export function toPublicAISettings(
  cfg: StatelessAIConfig,
  healthCheck: LocalHealthCheck | null = null
): AISettings {
  return {
    mode: cfg.mode,
    cloud_provider: cfg.cloud_provider,
    cloud_model: cfg.cloud_model,
    cloud_base_url: cfg.cloud_base_url || "https://api.tokenrouter.io/v1",
    has_cloud_key: Boolean(cfg.cloud_api_key.trim()),
    local_url: cfg.local_url,
    local_model: cfg.local_model,
    has_local_token: Boolean(cfg.local_token.trim()),
    local_context_tokens: cfg.local_context_tokens,
    usage_count: getLocalAIUsageCount(),
    health_check: healthCheck
  };
}

export function saveLocalAIConfig(
  payload: AISettingsUpdatePayload,
  healthCheck: LocalHealthCheck | null = null
): { config: StatelessAIConfig; settings: AISettings } {
  const prev = getStoredAIConfig();
  let nextCloudKey = prev.cloud_api_key;
  if (payload.clear_cloud_key) {
    nextCloudKey = "";
  } else if (payload.cloud_api_key && payload.cloud_api_key.trim()) {
    nextCloudKey = payload.cloud_api_key.trim();
  }

  let nextLocalToken = prev.local_token;
  if (payload.clear_local_token) {
    nextLocalToken = "";
  } else if (payload.local_token && payload.local_token.trim()) {
    nextLocalToken = payload.local_token.trim();
  }

  const next: StatelessAIConfig = {
    mode: payload.mode,
    cloud_provider: payload.cloud_provider,
    cloud_model: payload.cloud_model.trim() || "gpt-4o-mini",
    cloud_base_url:
      (payload.cloud_base_url ?? "").trim() || "https://api.tokenrouter.io/v1",
    cloud_api_key: nextCloudKey,
    local_url: payload.local_url.trim(),
    local_model: payload.local_model.trim(),
    local_token: nextLocalToken,
    local_context_tokens: Number(payload.local_context_tokens) || 4096
  };

  localStorage.setItem(AI_CONFIG_KEY, JSON.stringify(next));
  return {
    config: next,
    settings: toPublicAISettings(next, healthCheck)
  };
}

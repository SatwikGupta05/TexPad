import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import CodeMirror, { ReactCodeMirrorRef } from "@uiw/react-codemirror";
import { EditorView } from "@codemirror/view";
import {
  AlertTriangle,
  Bot,
  Check,
  CheckCircle2,
  Copy,
  FileCode2,
  Home,
  Loader2,
  Play,
  Plus,
  Trash2,
  X
} from "lucide-react";
import {
  buildFigureSnippet,
  compileProject,
  createProject,
  deleteImage,
  deleteProject,
  deleteProjectFile,
  explainCompileError,
  getAISettings,
  getCompiledPdfBytes,
  getFigureBlob,
  getProject,
  listProjects,
  lookupSyncTex,
  readTextFile,
  renameImage,
  sendAIChat,
  uploadImage,
  writeTextFile
} from "./api";
import AISettingsModal from "./AISettingsModal";
import EditorChatBox, {
  type EditorChatEditEntry,
  type EditorChatMessage
} from "./EditorChatBox";
import HomePage from "./HomePage";
import {
  latexLanguage,
  monochromeEditorTheme,
  monochromeHighlightStyle
} from "./latexLanguage";
import { parseLatexOutline } from "./latexOutline";
import LocalModelGuidePage from "./LocalModelGuidePage";
import PdfPreview, { type PdfClickPayload } from "./PdfPreview";
import type {
  AISettings,
  CompileErrorItem,
  CompileResponse,
  ExplainErrorResponse,
  ProjectDetail,
  ProjectFileMeta,
  ProjectSummary
} from "./types";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function getProjectIdFromPath(pathname: string): string | null {
  const match = /^\/project\/([^/]+)\/?$/.exec(pathname);
  return match ? decodeURIComponent(match[1]) : null;
}

function isLocalGuidePath(pathname: string): boolean {
  return /^\/guide\/local-model\/?$/.test(pathname);
}

function LocalFigureThumb({
  projectId,
  path,
  updatedAt
}: {
  projectId: string;
  path: string;
  updatedAt: string;
}) {
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    void getFigureBlob(projectId, path).then((blob) => {
      if (!active || !blob) return;
      objectUrl = URL.createObjectURL(blob);
      setSrc(objectUrl);
    });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [projectId, path, updatedAt]);

  if (!src) {
    return <div className="figure-pdf-thumb">IMG</div>;
  }
  return <img className="figure-thumb" src={src} alt={path} />;
}

function applyProposedEditToText(
  source: string,
  target: string,
  replacement: string
): string | null {
  const normalizedDoc = source.replace(/\r\n/g, "\n");
  if (target === "__FULL_DOCUMENT__") {
    return replacement;
  }
  if (target === "__APPEND_BEFORE_END__" || target === "") {
    const endIdx = normalizedDoc.lastIndexOf("\\end{document}");
    if (endIdx !== -1) {
      const before = normalizedDoc.slice(0, endIdx).replace(/\s+$/, "");
      return `${before}\n\n${replacement}\n\n${normalizedDoc.slice(endIdx)}`;
    }
    return `${normalizedDoc.replace(/\s+$/, "")}\n\n${replacement}\n`;
  }

  const normalizedTarget = target.replace(/\r\n/g, "\n");
  const exactIdx = normalizedDoc.indexOf(normalizedTarget);
  if (exactIdx !== -1) {
    return (
      normalizedDoc.slice(0, exactIdx) +
      replacement +
      normalizedDoc.slice(exactIdx + normalizedTarget.length)
    );
  }

  // Fallback: match lines ignoring leading/trailing whitespace differences
  const docLines = normalizedDoc.split("\n");
  const targetLines = normalizedTarget
    .split("\n")
    .map((l) => l.trim())
    .filter((l, i, arr) => !(l === "" && (i === 0 || i === arr.length - 1)));
  if (targetLines.length > 0) {
    for (let i = 0; i <= docLines.length - targetLines.length; i++) {
      let matched = true;
      for (let j = 0; j < targetLines.length; j++) {
        if (docLines[i + j].trim() !== targetLines[j]) {
          matched = false;
          break;
        }
      }
      if (matched) {
        const nextLines = [
          ...docLines.slice(0, i),
          replacement,
          ...docLines.slice(i + targetLines.length)
        ];
        return nextLines.join("\n");
      }
    }
  }

  return null;
}

export default function App() {
  const [routePathname, setRoutePathname] = useState<string>(
    () => window.location.pathname
  );
  const routeProjectId = useMemo(
    () => getProjectIdFromPath(routePathname),
    [routePathname]
  );
  const showingLocalGuide = useMemo(
    () => isLocalGuidePath(routePathname),
    [routePathname]
  );
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [loadingProjects, setLoadingProjects] = useState<boolean>(true);
  const [creatingProject, setCreatingProject] = useState<boolean>(false);

  const [currentProject, setCurrentProject] = useState<ProjectDetail | null>(null);
  const [activeFilePath, setActiveFilePath] = useState<string>("main.tex");
  const [editorValue, setEditorValue] = useState<string>("");
  const [savedValue, setSavedValue] = useState<string>("");
  const [loadingProject, setLoadingProject] = useState<boolean>(false);
  const [saving, setSaving] = useState<boolean>(false);
  const [compiling, setCompiling] = useState<boolean>(false);
  const [uploading, setUploading] = useState<boolean>(false);
  const [compileResult, setCompileResult] = useState<CompileResponse | null>(null);
  const [pdfBytes, setPdfBytes] = useState<Uint8Array | null>(null);
  const [bannerError, setBannerError] = useState<string | null>(null);
  const [bannerInfo, setBannerInfo] = useState<string | null>(null);

  const [showNewProjectModal, setShowNewProjectModal] = useState<boolean>(false);
  const [newProjectName, setNewProjectName] = useState<string>("");

  const [showNewFileForm, setShowNewFileForm] = useState<boolean>(false);
  const [newFileName, setNewFileName] = useState<string>("");

  const [renamingFigurePath, setRenamingFigurePath] = useState<string | null>(null);
  const [renameFigureValue, setRenameFigureValue] = useState<string>("");
  const [renamingBusy, setRenamingBusy] = useState<boolean>(false);

  const [aiSettings, setAiSettings] = useState<AISettings | null>(null);
  const [showAISettings, setShowAISettings] = useState<boolean>(false);
  const [explainingErrorIdx, setExplainingErrorIdx] = useState<number | null>(null);
  const [aiExplanation, setAiExplanation] = useState<ExplainErrorResponse | null>(null);
  const [aiErrorMsg, setAiErrorMsg] = useState<string | null>(null);
  const [copiedFix, setCopiedFix] = useState<boolean>(false);
  const [lastNonGuidePath, setLastNonGuidePath] = useState<string>("/");

  const [chatMessages, setChatMessages] = useState<EditorChatMessage[]>([]);
  const [chatSending, setChatSending] = useState<boolean>(false);
  const [chatError, setChatError] = useState<string | null>(null);

  const [sidebarWidth, setSidebarWidth] = useState<number>(() => {
    const saved = Number(localStorage.getItem("texpad.sidebarWidth"));
    return Number.isFinite(saved) && saved >= 180 && saved <= 480 ? saved : 270;
  });
  const [editorPercent, setEditorPercent] = useState<number>(() => {
    const saved = Number(localStorage.getItem("texpad.editorPercent"));
    return Number.isFinite(saved) && saved >= 25 && saved <= 75 ? saved : 50;
  });
  const [chatHeight, setChatHeight] = useState<number>(() => {
    const saved = Number(localStorage.getItem("texpad.chatHeight"));
    return Number.isFinite(saved) && saved >= 130 && saved <= 520 ? saved : 210;
  });
  const [resizingActive, setResizingActive] = useState<boolean>(false);
  const [cursorLine, setCursorLine] = useState<number>(1);

  const splitContainerRef = useRef<HTMLDivElement>(null);
  const editorRef = useRef<ReactCodeMirrorRef>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const isDirty = editorValue !== savedValue;

  const textFiles = useMemo(
    () => (currentProject?.files ?? []).filter((f) => f.kind === "text"),
    [currentProject]
  );

  const figureFiles = useMemo(
    () =>
      (currentProject?.files ?? []).filter(
        (f) => f.kind === "image" || f.kind === "pdf"
      ),
    [currentProject]
  );

  const outlineSections = useMemo(
    () => parseLatexOutline(editorValue),
    [editorValue]
  );

  const activeSectionId = useMemo(() => {
    let currentId: string | null = null;
    for (const sec of outlineSections) {
      if (sec.line <= cursorLine) {
        currentId = sec.id;
      } else {
        break;
      }
    }
    return currentId;
  }, [outlineSections, cursorLine]);

  const navigateTo = useCallback((path: string) => {
    if (!isLocalGuidePath(window.location.pathname) && isLocalGuidePath(path)) {
      setLastNonGuidePath(window.location.pathname || "/");
    }
    if (window.location.pathname !== path) {
      window.history.pushState({}, "", path);
    }
    setRoutePathname(path);
  }, []);

  useEffect(() => {
    const onPopState = () => {
      setRoutePathname(window.location.pathname);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    localStorage.setItem("texpad.sidebarWidth", String(Math.round(sidebarWidth)));
  }, [sidebarWidth]);

  useEffect(() => {
    localStorage.setItem("texpad.editorPercent", String(Math.round(editorPercent)));
  }, [editorPercent]);

  useEffect(() => {
    localStorage.setItem("texpad.chatHeight", String(Math.round(chatHeight)));
  }, [chatHeight]);

  const startResizeSidebar = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const startX = e.clientX;
    const startWidth = sidebarWidth;
    setResizingActive(true);

    const onMove = (ev: PointerEvent) => {
      const next = Math.max(180, Math.min(480, startWidth + (ev.clientX - startX)));
      setSidebarWidth(next);
    };
    const onUp = () => {
      setResizingActive(false);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const startResizeEditorPreview = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const container = splitContainerRef.current;
    if (!container) return;
    setResizingActive(true);

    const onMove = (ev: PointerEvent) => {
      const rect = container.getBoundingClientRect();
      if (rect.width <= 0) return;
      const pct = ((ev.clientX - rect.left) / rect.width) * 100;
      setEditorPercent(Math.max(25, Math.min(75, pct)));
    };
    const onUp = () => {
      setResizingActive(false);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const startResizeChat = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const startY = e.clientY;
    const startH = chatHeight;
    setResizingActive(true);

    const onMove = (ev: PointerEvent) => {
      const next = Math.max(130, Math.min(520, startH + (startY - ev.clientY)));
      setChatHeight(next);
    };
    const onUp = () => {
      setResizingActive(false);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const refreshAISettings = useCallback(async () => {
    try {
      const settings = await getAISettings();
      setAiSettings(settings);
    } catch {
      // Non-fatal if backend is starting
    }
  }, []);

  useEffect(() => {
    void refreshAISettings();
  }, [refreshAISettings]);

  const refreshProjects = useCallback(async () => {
    setLoadingProjects(true);
    try {
      const list = await listProjects();
      setProjects(list);
    } catch (err) {
      setBannerError(
        err instanceof Error ? err.message : "Unable to connect to backend API."
      );
    } finally {
      setLoadingProjects(false);
    }
  }, []);

  useEffect(() => {
    void refreshProjects();
  }, [refreshProjects]);

  const openFile = useCallback(async (projectId: string, path: string) => {
    const contentResp = await readTextFile(projectId, path);
    setActiveFilePath(contentResp.path);
    setEditorValue(contentResp.content);
    setSavedValue(contentResp.content);
  }, []);

  const loadProject = useCallback(
    async (projectId: string, targetFile?: string) => {
      setLoadingProject(true);
      setBannerError(null);
      setBannerInfo(null);
      try {
        const detail = await getProject(projectId);
        setCurrentProject(detail);
        setCompileResult(null);
        setChatMessages([]);
        setChatError(null);
        setAiExplanation(null);
        setAiErrorMsg(null);
        if (detail.pdf_available) {
          const cachedPdf = await getCompiledPdfBytes(detail.id);
          setPdfBytes(cachedPdf);
        } else {
          setPdfBytes(null);
        }
        const preferred =
          targetFile ||
          detail.files.find((f) => f.path === detail.main_file)?.path ||
          detail.files.find((f) => f.kind === "text")?.path;
        if (preferred) {
          await openFile(detail.id, preferred);
        } else {
          setActiveFilePath("");
          setEditorValue("");
          setSavedValue("");
        }
      } catch (err) {
        setCurrentProject(null);
        setBannerError(err instanceof Error ? err.message : "Failed to load project.");
      } finally {
        setLoadingProject(false);
      }
    },
    [openFile]
  );

  useEffect(() => {
    if (routeProjectId) {
      void loadProject(routeProjectId);
    } else {
      setCurrentProject(null);
      setCompileResult(null);
      setPdfBytes(null);
      setBannerInfo(null);
      void refreshProjects();
    }
  }, [routeProjectId, loadProject, refreshProjects]);

  const handleSave = useCallback(async (): Promise<boolean> => {
    if (!currentProject || !activeFilePath) return true;
    if (!isDirty) return true;
    setSaving(true);
    setBannerError(null);
    try {
      const updated = await writeTextFile(
        currentProject.id,
        activeFilePath,
        editorValue
      );
      setSavedValue(editorValue);
      setCurrentProject((prev) =>
        prev
          ? {
              ...prev,
              files: prev.files.map((f) => (f.path === updated.path ? updated : f))
            }
          : prev
      );
      return true;
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Failed to save file.");
      return false;
    } finally {
      setSaving(false);
    }
  }, [activeFilePath, currentProject, editorValue, isDirty]);

  const handleCompile = useCallback(async () => {
    if (!currentProject) return;
    setBannerError(null);
    setBannerInfo(null);
    setAiExplanation(null);
    setAiErrorMsg(null);
    const savedOk = await handleSave();
    if (!savedOk) return;

    setCompiling(true);
    try {
      const result = await compileProject(currentProject.id);
      setCompileResult(result);
      setCurrentProject((prev) =>
        prev
          ? {
              ...prev,
              last_compile_status: result.status,
              pdf_available: result.pdf_available
            }
          : prev
      );
      if (result.success) {
        const compiledBytes = await getCompiledPdfBytes(currentProject.id);
        setPdfBytes(compiledBytes);
      }
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Compile request failed.");
    } finally {
      setCompiling(false);
    }
  }, [currentProject, handleSave]);

  useEffect(() => {
    if (!routeProjectId) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        void handleSave();
      } else if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        void handleCompile();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleCompile, handleSave, routeProjectId]);

  const handleGoHome = async () => {
    if (currentProject && isDirty) {
      await handleSave();
    }
    navigateTo("/");
  };

  const handleOpenProject = async (projectId: string) => {
    if (currentProject && isDirty) {
      const savedOk = await handleSave();
      if (!savedOk) return;
    }
    navigateTo(`/project/${encodeURIComponent(projectId)}`);
  };

  const handleStartWriting = async () => {
    if (projects.length > 0) {
      navigateTo(`/project/${encodeURIComponent(projects[0].id)}`);
      return;
    }
    setCreatingProject(true);
    setBannerError(null);
    try {
      const created = await createProject("My First Paper");
      await refreshProjects();
      navigateTo(`/project/${encodeURIComponent(created.id)}`);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Could not create project.");
    } finally {
      setCreatingProject(false);
    }
  };

  const handleSelectFile = async (file: ProjectFileMeta) => {
    if (!currentProject || file.path === activeFilePath) return;
    if (isDirty) {
      const savedOk = await handleSave();
      if (!savedOk) return;
    }
    try {
      await openFile(currentProject.id, file.path);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Failed to open file.");
    }
  };

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = newProjectName.trim();
    if (!trimmed) return;
    setCreatingProject(true);
    setBannerError(null);
    try {
      const created = await createProject(trimmed);
      await refreshProjects();
      setShowNewProjectModal(false);
      setNewProjectName("");
      navigateTo(`/project/${encodeURIComponent(created.id)}`);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Could not create project.");
    } finally {
      setCreatingProject(false);
    }
  };

  const handleDeleteProject = async (target: ProjectSummary) => {
    if (!window.confirm(`Delete project "${target.name}" and all its files?`)) {
      return;
    }
    try {
      await deleteProject(target.id);
      await refreshProjects();
      if (currentProject?.id === target.id) {
        navigateTo("/");
      }
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Failed to delete project.");
    }
  };

  const handleCreateTextFile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentProject) return;
    let name = newFileName.trim();
    if (!name) return;
    if (!name.includes(".")) {
      name = `${name}.tex`;
    }
    setBannerError(null);
    try {
      if (isDirty) {
        await handleSave();
      }
      const starter =
        name.endsWith(".bib") ? "% Bibliography entries\n" : `% ${name}\n`;
      await writeTextFile(currentProject.id, name, starter);
      const refreshed = await getProject(currentProject.id);
      setCurrentProject(refreshed);
      await openFile(currentProject.id, name);
      setNewFileName("");
      setShowNewFileForm(false);
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Failed to create file.");
    }
  };

  const handleDeleteFile = async (path: string) => {
    if (!currentProject) return;
    try {
      await deleteProjectFile(currentProject.id, path);
      const refreshed = await getProject(currentProject.id);
      setCurrentProject(refreshed);
      if (activeFilePath === path) {
        await openFile(currentProject.id, refreshed.main_file);
      }
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Failed to delete file.");
    }
  };

  const handleStartRenameFigure = (fig: ProjectFileMeta) => {
    setBannerError(null);
    setRenamingFigurePath(fig.path);
    setRenameFigureValue(fig.path.replace(/^figures\//, ""));
  };

  const handleSubmitRenameFigure = async (
    e: React.FormEvent,
    oldPath: string
  ) => {
    e.preventDefault();
    if (!currentProject) return;
    const trimmed = renameFigureValue.trim();
    if (!trimmed) return;
    setRenamingBusy(true);
    setBannerError(null);
    setBannerInfo(null);
    try {
      const updated = await renameImage(currentProject.id, oldPath, trimmed);
      const refreshed = await getProject(currentProject.id);
      setCurrentProject(refreshed);
      setRenamingFigurePath(null);
      setRenameFigureValue("");
      if (updated.path !== oldPath) {
        setBannerInfo(`Renamed ${oldPath} → ${updated.path}`);
      }
    } catch (err) {
      setBannerError(
        err instanceof Error ? err.message : "Failed to rename image."
      );
    } finally {
      setRenamingBusy(false);
    }
  };

  const handleDeleteFigure = async (path: string) => {
    if (!currentProject) return;
    setBannerError(null);
    setBannerInfo(null);
    try {
      await deleteImage(currentProject.id, path);
      if (renamingFigurePath === path) {
        setRenamingFigurePath(null);
        setRenameFigureValue("");
      }
      const refreshed = await getProject(currentProject.id);
      setCurrentProject(refreshed);
      setBannerInfo(`Deleted ${path} from workspace.`);
    } catch (err) {
      setBannerError(
        err instanceof Error ? err.message : "Failed to delete image."
      );
    }
  };

  const handleExplainError = async (errItem: CompileErrorItem, idx: number) => {
    if (!currentProject) return;
    setExplainingErrorIdx(idx);
    setAiExplanation(null);
    setAiErrorMsg(null);
    setCopiedFix(false);
    try {
      const savedOk = await handleSave();
      if (!savedOk) return;
      const result = await explainCompileError(currentProject.id, {
        file: errItem.file,
        line: errItem.line,
        message: errItem.message
      });
      setAiExplanation(result);
      setAiSettings((prev) =>
        prev ? { ...prev, usage_count: result.usage_count } : prev
      );
    } catch (err) {
      setAiErrorMsg(
        err instanceof Error ? err.message : "Failed to explain error."
      );
    } finally {
      setExplainingErrorIdx(null);
    }
  };

  const handleCopySuggestedFix = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedFix(true);
      setTimeout(() => setCopiedFix(false), 1800);
    } catch {
      insertSnippetAtCursor(text);
    }
  };

  const handleSendEditorChat = async (instruction: string) => {
    if (!currentProject || !activeFilePath) return;
    setChatError(null);
    const savedOk = await handleSave();
    if (!savedOk) return;

    const historyPayload = chatMessages.slice(-6).map((m) => ({
      role: m.role,
      content: m.content
    }));
    const userMsg: EditorChatMessage = {
      id: `u-${Date.now()}`,
      role: "user",
      content: instruction
    };
    setChatMessages((prev) => [...prev, userMsg]);
    setChatSending(true);

    try {
      const res = await sendAIChat(currentProject.id, {
        file: activeFilePath,
        instruction,
        history: historyPayload
      });

      setAiSettings((prev) =>
        prev ? { ...prev, usage_count: res.usage_count } : prev
      );

      const assistantMsg: EditorChatMessage = {
        id: `a-${Date.now()}`,
        role: "assistant",
        content: res.reply,
        file: res.file,
        edits: res.edits.map((e) => ({ ...e, status: "pending" })),
        meta: `${res.model} · ${res.estimated_input_tokens}/${res.context_limit_tokens} tok${
          res.system_prompt_sent ? " · sys" : ""
        }${res.was_trimmed ? " · trimmed" : ""}`
      };
      setChatMessages((prev) => [...prev, assistantMsg]);
    } catch (err) {
      setChatError(
        err instanceof Error ? err.message : "AI chat request failed."
      );
    } finally {
      setChatSending(false);
    }
  };

  const handleApproveChatEdit = async (
    messageId: string,
    editIndex: number,
    file: string,
    edit: EditorChatEditEntry,
    compileAfter: boolean
  ) => {
    if (!currentProject) return;
    setChatError(null);
    try {
      const currentText =
        activeFilePath === file
          ? editorValue
          : (await readTextFile(currentProject.id, file)).content;
      const nextText = applyProposedEditToText(
        currentText,
        edit.target,
        edit.replacement
      );
      if (nextText === null) {
        setChatError(
          `Could not locate exact target text in ${file}. The file may have been modified since the suggestion.`
        );
        return;
      }

      await writeTextFile(currentProject.id, file, nextText);
      if (activeFilePath === file) {
        setEditorValue(nextText);
        setSavedValue(nextText);
      }
      const refreshed = await getProject(currentProject.id);
      setCurrentProject(refreshed);

      setChatMessages((prev) =>
        prev.map((m) =>
          m.id === messageId && m.edits
            ? {
                ...m,
                edits: m.edits.map((item, i) =>
                  i === editIndex
                    ? { ...item, status: "applied", previousCode: currentText }
                    : item
                )
              }
            : m
        )
      );

      if (compileAfter) {
        setCompiling(true);
        try {
          const result = await compileProject(currentProject.id);
          setCompileResult(result);
          setCurrentProject((prev) =>
            prev
              ? {
                  ...prev,
                  last_compile_status: result.status,
                  pdf_available: result.pdf_available
                }
              : prev
          );
          if (result.success) {
            const compiledBytes = await getCompiledPdfBytes(currentProject.id);
            setPdfBytes(compiledBytes);
          }
        } finally {
          setCompiling(false);
        }
      }
    } catch (err) {
      setChatError(
        err instanceof Error ? err.message : "Failed to apply AI edit."
      );
    }
  };

  const handleDismissChatEdit = (messageId: string, editIndex: number) => {
    setChatMessages((prev) =>
      prev.map((m) =>
        m.id === messageId && m.edits
          ? {
              ...m,
              edits: m.edits.map((item, i) =>
                i === editIndex ? { ...item, status: "dismissed" } : item
              )
            }
          : m
      )
    );
  };

  const handleUndoChatEdit = async (
    messageId: string,
    editIndex: number,
    file: string,
    previousCode: string
  ) => {
    if (!currentProject) return;
    setChatError(null);
    try {
      await writeTextFile(currentProject.id, file, previousCode);
      if (activeFilePath === file) {
        setEditorValue(previousCode);
        setSavedValue(previousCode);
      }
      setChatMessages((prev) =>
        prev.map((m) =>
          m.id === messageId && m.edits
            ? {
                ...m,
                edits: m.edits.map((item, i) =>
                  i === editIndex ? { ...item, status: "reverted" } : item
                )
              }
            : m
        )
      );
    } catch (err) {
      setChatError(
        err instanceof Error ? err.message : "Failed to undo AI edit."
      );
    }
  };

  const handleImageUpload = async (files: FileList | null) => {
    if (!currentProject || !files || files.length === 0) return;
    setUploading(true);
    setBannerError(null);
    setBannerInfo(null);
    try {
      const file = files[0];
      const result = await uploadImage(currentProject.id, file);
      const refreshed = await getProject(currentProject.id);
      setCurrentProject(refreshed);
      setBannerInfo(
        `Uploaded ${result.file.path}. Click "Insert Figure" to add it to your document.`
      );
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Image upload failed.");
    } finally {
      setUploading(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    }
  };

  const insertSnippetAtCursor = (snippet: string) => {
    const view = editorRef.current?.view;
    if (view) {
      const { from, to } = view.state.selection.main;
      const prefix = from > 0 && editorValue[from - 1] !== "\n" ? "\n" : "";
      const insertText = `${prefix}${snippet}\n`;
      view.dispatch({
        changes: { from, to, insert: insertText },
        selection: { anchor: from + insertText.length }
      });
      view.focus();
      return;
    }
    setEditorValue((prev) => `${prev.trimEnd()}\n\n${snippet}\n`);
  };

  const jumpToLine = async (
    filePath: string,
    lineNumber: number | null,
    hintWord?: string
  ) => {
    if (!currentProject) return;
    const targetExists = currentProject.files.some(
      (f) => f.path === filePath && f.kind === "text"
    );
    if (targetExists && filePath !== activeFilePath) {
      if (isDirty) {
        await handleSave();
      }
      await openFile(currentProject.id, filePath);
    }
    if (!lineNumber) return;
    requestAnimationFrame(() => {
      const view = editorRef.current?.view;
      if (!view) return;
      const clampedLine = Math.max(1, Math.min(lineNumber, view.state.doc.lines));
      const lineInfo = view.state.doc.line(clampedLine);
      let cursorOffset = lineInfo.from;

      if (hintWord && hintWord.length >= 2) {
        const needle = hintWord.toLowerCase();
        const searchStart = Math.max(1, clampedLine - 2);
        const searchEnd = Math.min(view.state.doc.lines, clampedLine + 2);
        // Prefer exact line first, then adjacent lines
        const order = [clampedLine];
        for (let ln = searchStart; ln <= searchEnd; ln++) {
          if (ln !== clampedLine) order.push(ln);
        }
        for (const ln of order) {
          const info = view.state.doc.line(ln);
          const idx = info.text.toLowerCase().indexOf(needle);
          if (idx !== -1) {
            cursorOffset = info.from + idx;
            break;
          }
        }
      }

      view.dispatch({
        selection: { anchor: cursorOffset },
        effects: EditorView.scrollIntoView(cursorOffset, { y: "center" })
      });
      view.focus();
    });
  };

  const handlePdfClick = async (click: PdfClickPayload) => {
    if (!currentProject) return;
    try {
      const sync = await lookupSyncTex(
        currentProject.id,
        click.page,
        click.x,
        click.y
      );
      if (sync.found && sync.file && sync.line) {
        await jumpToLine(sync.file, sync.line, click.clickedWord);
        return;
      }
    } catch {
      // Fall back to local text search below
    }

    const searchTarget =
      click.clickedWord.length >= 3 ? click.clickedWord : click.phrase;
    if (!searchTarget || !activeFilePath) return;
    const view = editorRef.current?.view;
    if (!view) return;
    const docText = view.state.doc.toString();
    const pos = docText.toLowerCase().indexOf(searchTarget.toLowerCase());
    if (pos !== -1) {
      view.dispatch({
        selection: { anchor: pos },
        effects: EditorView.scrollIntoView(pos, { y: "center" })
      });
      view.focus();
    }
  };

  const handleDownloadPdf = () => {
    if (!currentProject || !pdfBytes) return;
    const safeName =
      currentProject.name.replace(/[^a-zA-Z0-9_-]+/g, "_").replace(/^_+|_+$/g, "") ||
      "document";
    const copy = new Uint8Array(pdfBytes.byteLength);
    copy.set(pdfBytes);
    const blob = new Blob([copy.buffer], { type: "application/pdf" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${safeName}.pdf`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const renderStatusPill = () => {
    if (compiling) {
      return (
        <span className="status-indicator is-active">
          <Loader2 size={12} className="spin" /> Compiling
        </span>
      );
    }
    if (!compileResult) {
      if (currentProject?.pdf_available) {
        return (
          <span className="status-indicator is-ready">
            <span className="status-dot" /> PDF ready
          </span>
        );
      }
      return <span className="status-indicator">Not compiled</span>;
    }
    if (compileResult.success) {
      return (
        <span className="status-indicator is-ready">
          <CheckCircle2 size={12} /> {compileResult.duration_ms} ms
        </span>
      );
    }
    if (compileResult.status === "unavailable") {
      return (
        <span className="status-indicator is-warn">
          <AlertTriangle size={12} /> Compiler missing
        </span>
      );
    }
    return (
      <span className="status-indicator is-warn">
        <AlertTriangle size={12} />{" "}
        {compileResult.status === "timeout" ? "Timed out" : "Compile error"}
      </span>
    );
  };

  const modalNode = showNewProjectModal && (
    <div
      className="modal-backdrop"
      onClick={() => setShowNewProjectModal(false)}
    >
      <form
        className="modal-card"
        onClick={(e) => e.stopPropagation()}
        onSubmit={handleCreateProject}
      >
        <h3 style={{ margin: 0, fontSize: 16 }}>Create New Project</h3>
        <p style={{ margin: 0, fontSize: 13, color: "var(--text-secondary)" }}>
          Starts with a default article template, title block, equation
          example, and bibliography stub.
        </p>
        <input
          className="text-input"
          placeholder="e.g. Research Notes"
          value={newProjectName}
          onChange={(e) => setNewProjectName(e.target.value)}
          autoFocus
        />
        <div className="modal-actions">
          <button
            type="button"
            className="btn"
            onClick={() => setShowNewProjectModal(false)}
          >
            Cancel
          </button>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={creatingProject}
          >
            Create Project
          </button>
        </div>
      </form>
    </div>
  );

  if (showingLocalGuide) {
    return (
      <LocalModelGuidePage onBack={() => navigateTo(lastNonGuidePath || "/")} />
    );
  }

  if (!routeProjectId) {
    return (
      <>
        <HomePage
          projects={projects}
          loading={loadingProjects}
          creating={creatingProject}
          error={bannerError}
          onDismissError={() => setBannerError(null)}
          onOpenProject={(id) => void handleOpenProject(id)}
          onStartWriting={() => void handleStartWriting()}
          onOpenNewProjectModal={() => setShowNewProjectModal(true)}
          onDeleteProject={(proj) => void handleDeleteProject(proj)}
        />
        {modalNode}
        <AISettingsModal
          open={showAISettings}
          initialSettings={aiSettings}
          onClose={() => setShowAISettings(false)}
          onSaved={(updated) => setAiSettings(updated)}
          onOpenLocalGuide={() => navigateTo("/guide/local-model")}
        />
      </>
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <button
            type="button"
            className="brand brand-button"
            onClick={() => void handleGoHome()}
            title="Back to TexPad Home"
          >
            <span className="brand-badge">T</span>
            <span>TexPad</span>
          </button>

          <span className="topbar-sep" aria-hidden="true">/</span>

          <select
            className="project-select"
            value={currentProject?.id ?? routeProjectId}
            onChange={(e) => {
              if (e.target.value) void handleOpenProject(e.target.value);
            }}
            aria-label="Select project"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>

          <div className="topbar-icon-group">
            <button
              type="button"
              className="btn-topbar-ghost"
              onClick={() => setShowNewProjectModal(true)}
              title="New Project"
            >
              New project
            </button>
            <button
              type="button"
              className="btn-topbar-ghost is-icon"
              onClick={() => void handleGoHome()}
              title="Back to Home"
              aria-label="Back to Home"
            >
              <Home size={14} />
            </button>
            {currentProject && (
              <button
                type="button"
                className="btn-topbar-ghost is-icon"
                onClick={() => void handleDeleteProject(currentProject)}
                title="Delete project"
                aria-label="Delete project"
              >
                <Trash2 size={14} />
              </button>
            )}
          </div>
        </div>

        <div className="topbar-right">
          {renderStatusPill()}
          <span className="topbar-divider" aria-hidden="true" />
          <button
            type="button"
            className="btn-topbar-ghost"
            onClick={() => setShowAISettings(true)}
            title="Configure Cloud or Local AI model"
          >
            <span>AI settings</span>
            {aiSettings && aiSettings.usage_count > 0 && (
              <span className="ai-usage-count">{aiSettings.usage_count}</span>
            )}
          </button>
          <button
            type="button"
            className={`btn-topbar-ghost ${isDirty ? "is-dirty" : ""}`}
            disabled={!isDirty || saving || !currentProject}
            onClick={() => void handleSave()}
            title="Save (Ctrl+S)"
          >
            {saving ? "Saving..." : isDirty ? "Save" : "Saved"}
          </button>
          <div className="topbar-compile-group">
            <button
              type="button"
              className="btn-compile"
              disabled={compiling || !currentProject}
              onClick={() => void handleCompile()}
              title="Compile (Ctrl+Enter)"
            >
              {compiling && <Loader2 size={13} className="spin" />}
              <span>{compiling ? "Compiling" : "Compile"}</span>
            </button>
            {currentProject?.pdf_available && pdfBytes && (
              <button
                type="button"
                className="btn-download-pdf"
                onClick={handleDownloadPdf}
                title="Download PDF"
              >
                PDF
              </button>
            )}
          </div>
        </div>
      </header>

      {bannerError && (
        <div className="banner banner-error" role="alert">
          <span>{bannerError}</span>
          <button
            type="button"
            className="btn-ghost"
            onClick={() => setBannerError(null)}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {bannerInfo && (
        <div className="banner banner-info">
          <span>{bannerInfo}</span>
          <button
            type="button"
            className="btn-ghost"
            onClick={() => setBannerInfo(null)}
          >
            <X size={14} />
          </button>
        </div>
      )}

      {!loadingProject && !currentProject ? (
        <div className="empty-state">
          <AlertTriangle size={28} />
          <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>
            Project not found
          </div>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void handleGoHome()}
          >
            <Home size={15} />
            Return to TexPad Home
          </button>
        </div>
      ) : (
        <main className={`workspace ${resizingActive ? "is-resizing" : ""}`}>
          <aside className="sidebar" style={{ width: sidebarWidth }}>
            <div className="sidebar-section">
              <div className="section-header">
                <span>Files</span>
                <button
                  type="button"
                  className="btn-section-action"
                  onClick={() => setShowNewFileForm((v) => !v)}
                >
                  + New
                </button>
              </div>

              {showNewFileForm && (
                <form className="inline-form" onSubmit={handleCreateTextFile}>
                  <input
                    className="text-input"
                    placeholder="sections/intro.tex"
                    value={newFileName}
                    onChange={(e) => setNewFileName(e.target.value)}
                    autoFocus
                  />
                  <button type="submit" className="btn btn-primary btn-sm">
                    Add
                  </button>
                </form>
              )}

              <div className="file-list">
                {textFiles.map((file) => (
                  <div
                    key={file.id}
                    className={`file-item ${
                      file.path === activeFilePath ? "active" : ""
                    }`}
                    onClick={() => void handleSelectFile(file)}
                  >
                    <span className="file-item-name" title={file.path}>
                      <FileCode2 size={14} />
                      {file.path}
                    </span>
                    {file.path !== currentProject?.main_file && (
                      <button
                        type="button"
                        className="btn-ghost"
                        title={`Delete ${file.path}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleDeleteFile(file.path);
                        }}
                      >
                        <Trash2 size={13} />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>

            <div className="sidebar-section">
              <div className="section-header">
                <span>Outline</span>
                <span className="section-count">{outlineSections.length}</span>
              </div>
              {outlineSections.length === 0 ? (
                <p style={{ fontSize: 12, color: "var(--text-muted)", margin: 0 }}>
                  Add <code>\section&#123;...&#125;</code> headings to navigate
                  your document here.
                </p>
              ) : (
                <div className="outline-list">
                  {outlineSections.map((sec) => (
                    <button
                      key={sec.id}
                      type="button"
                      className={`outline-item level-${sec.level} ${
                        sec.id === activeSectionId ? "active" : ""
                      }`}
                      onClick={() =>
                        void jumpToLine(activeFilePath, sec.line, sec.title)
                      }
                      title={`Jump to line ${sec.line}: ${sec.title}`}
                    >
                      <span className="outline-title">{sec.title}</span>
                      <span className="outline-line">L{sec.line}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="sidebar-section">
              <div className="section-header">
                <span>Figures</span>
                <button
                  type="button"
                  className="btn-section-action"
                  disabled={uploading || !currentProject}
                  onClick={() => fileInputRef.current?.click()}
                >
                  {uploading ? "Uploading..." : "Upload"}
                </button>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".png,.jpg,.jpeg,.pdf,image/png,image/jpeg,application/pdf"
                  style={{ display: "none" }}
                  onChange={(e) => void handleImageUpload(e.target.files)}
                />
              </div>

              {figureFiles.length === 0 ? (
                <p style={{ fontSize: 12, color: "var(--text-muted)", margin: 0 }}>
                  Upload PNG, JPG, or PDF figures. Filenames are automatically
                  sanitized for LaTeX.
                </p>
              ) : (
                figureFiles.map((fig) => {
                  const isRenaming = renamingFigurePath === fig.path;
                  return (
                    <div key={fig.id} className="figure-card">
                      <div className="figure-row">
                        {fig.kind === "image" && currentProject ? (
                          <LocalFigureThumb
                            projectId={currentProject.id}
                            path={fig.path}
                            updatedAt={fig.updated_at}
                          />
                        ) : (
                          <div className="figure-pdf-thumb">PDF</div>
                        )}
                        <div className="figure-meta">
                          <div className="figure-name" title={fig.path}>
                            {fig.path.replace(/^figures\//, "")}
                          </div>
                          <div className="figure-size">
                            {fig.path} · {formatBytes(fig.size_bytes)}
                          </div>
                        </div>
                      </div>

                      {isRenaming ? (
                        <form
                          className="figure-rename-form"
                          onSubmit={(e) => void handleSubmitRenameFigure(e, fig.path)}
                        >
                          <input
                            className="text-input"
                            value={renameFigureValue}
                            onChange={(e) => setRenameFigureValue(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Escape") {
                                setRenamingFigurePath(null);
                                setRenameFigureValue("");
                              }
                            }}
                            disabled={renamingBusy}
                            autoFocus
                            aria-label="New figure filename"
                          />
                          <button
                            type="submit"
                            className="btn btn-primary btn-sm"
                            disabled={renamingBusy}
                            title="Save new name"
                          >
                            <Check size={13} />
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            disabled={renamingBusy}
                            title="Cancel rename"
                            onClick={() => {
                              setRenamingFigurePath(null);
                              setRenameFigureValue("");
                            }}
                          >
                            <X size={13} />
                          </button>
                        </form>
                      ) : (
                        <div className="figure-actions">
                          <button
                            type="button"
                            className="figure-action-btn is-primary"
                            onClick={() =>
                              insertSnippetAtCursor(buildFigureSnippet(fig.path))
                            }
                          >
                            Insert
                          </button>
                          <button
                            type="button"
                            className="figure-action-btn"
                            title={`Rename ${fig.path}`}
                            onClick={() => handleStartRenameFigure(fig)}
                          >
                            Rename
                          </button>
                          <button
                            type="button"
                            className="figure-action-btn is-icon"
                            title={`Delete ${fig.path} from workspace`}
                            aria-label={`Delete ${fig.path}`}
                            onClick={() => void handleDeleteFigure(fig.path)}
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </aside>

          <div
            className="pane-resizer-x"
            onPointerDown={startResizeSidebar}
            onDoubleClick={() => setSidebarWidth(270)}
            title="Drag to resize sidebar (double-click to reset)"
            role="separator"
            aria-orientation="vertical"
          />

          <div ref={splitContainerRef} className="workspace-split">
            <section
              className="editor-pane"
              style={{ width: `${editorPercent}%` }}
            >
              <div className="editor-tab-strip">
                <div className="editor-tab is-active">
                  <span>{activeFilePath || "No file selected"}</span>
                  {isDirty && (
                    <span className="editor-tab-dirty" title="Unsaved changes" />
                  )}
                </div>
                <span className="editor-shortcuts">
                  Ln {cursorLine} · Ctrl+S · Ctrl+↵
                </span>
              </div>
              <div className="editor-container">
                {loadingProject ? (
                  <div className="empty-state">
                    <Loader2 size={24} className="spin" />
                    <span>Loading project...</span>
                  </div>
                ) : (
                  <CodeMirror
                    ref={editorRef}
                    value={editorValue}
                    height="100%"
                    theme={monochromeEditorTheme}
                    extensions={[
                      latexLanguage,
                      monochromeHighlightStyle,
                      EditorView.lineWrapping
                    ]}
                    onStatistics={(stats) => setCursorLine(stats.line.number)}
                    onChange={(val) => setEditorValue(val)}
                  />
                )}
              </div>
              <EditorChatBox
                activeFilePath={activeFilePath}
                aiSettings={aiSettings}
                messages={chatMessages}
                sending={chatSending}
                chatError={chatError}
                chatHeight={chatHeight}
                onStartResize={startResizeChat}
                onResetHeight={() => setChatHeight(210)}
                onSend={handleSendEditorChat}
                onApproveEdit={handleApproveChatEdit}
                onDismissEdit={handleDismissChatEdit}
                onUndoEdit={handleUndoChatEdit}
                onClearChat={() => {
                  setChatMessages([]);
                  setChatError(null);
                }}
                onOpenSettings={() => setShowAISettings(true)}
              />
            </section>

            <div
              className="pane-resizer-x"
              onPointerDown={startResizeEditorPreview}
              onDoubleClick={() => setEditorPercent(50)}
              title="Drag to resize editor & preview (double-click to reset)"
              role="separator"
              aria-orientation="vertical"
            />

            <section className="preview-pane">
            {!currentProject?.pdf_available && (
              <div className="pane-header">
                <span>Preview</span>
                {compileResult && <span>{compileResult.summary}</span>}
              </div>
            )}

            {compileResult && !compileResult.success && (
              <div className="errors-panel">
                {compileResult.errors.map((err, index) => (
                  <div
                    key={`${err.file}-${err.line ?? "none"}-${index}`}
                    className={`error-item ${err.line ? "error-item-clickable" : ""}`}
                    onClick={() => void jumpToLine(err.file, err.line)}
                    title={err.line ? `Jump to ${err.file} line ${err.line}` : undefined}
                  >
                    <div style={{ flex: 1 }}>
                      <div style={{ fontWeight: 600, marginBottom: 2 }}>
                        {err.file}
                      </div>
                      <div style={{ color: "var(--text-secondary)" }}>
                        {err.message}
                      </div>
                    </div>
                    <div className="error-item-actions">
                      {err.line !== null && (
                        <span className="error-line-badge">Line {err.line}</span>
                      )}
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={explainingErrorIdx !== null}
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleExplainError(err, index);
                        }}
                      >
                        {explainingErrorIdx === index ? (
                          <Loader2 size={12} className="spin" />
                        ) : (
                          <Bot size={12} />
                        )}
                        {explainingErrorIdx === index ? "Analyzing..." : "Explain with AI"}
                      </button>
                    </div>
                  </div>
                ))}

                {aiErrorMsg && (
                  <div className="ai-explain-card">
                    <div className="ai-explain-header">
                      <span>AI Assistant</span>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setShowAISettings(true)}
                      >
                        Open AI Settings
                      </button>
                    </div>
                    <div className="ai-explain-body">{aiErrorMsg}</div>
                  </div>
                )}

                {aiExplanation && (
                  <div className="ai-explain-card">
                    <div className="ai-explain-header">
                      <span>
                        <Bot size={13} style={{ verticalAlign: "middle", marginRight: 5 }} />
                        {aiExplanation.provider} · {aiExplanation.model} ·{" "}
                        {aiExplanation.estimated_input_tokens}/{aiExplanation.context_limit_tokens} tokens
                        {aiExplanation.was_trimmed ? " (trimmed)" : ""} · Usage:{" "}
                        {aiExplanation.usage_count}
                      </span>
                      <button
                        type="button"
                        className="btn-ghost btn-sm"
                        onClick={() => setAiExplanation(null)}
                      >
                        <X size={13} />
                      </button>
                    </div>
                    <div className="ai-explain-body">
                      {aiExplanation.explanation}
                    </div>
                    {aiExplanation.suggested_fix && (
                      <div className="ai-fix-block">
                        <pre>{aiExplanation.suggested_fix}</pre>
                        <div className="ai-fix-actions">
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() =>
                              void handleCopySuggestedFix(
                                aiExplanation.suggested_fix
                              )
                            }
                          >
                            {copiedFix ? <Check size={12} /> : <Copy size={12} />}
                            {copiedFix ? "Copied" : "Copy Fix"}
                          </button>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            onClick={() =>
                              insertSnippetAtCursor(aiExplanation.suggested_fix)
                            }
                          >
                            <Plus size={12} />
                            Insert at Cursor
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {currentProject?.pdf_available && pdfBytes ? (
              <PdfPreview
                pdfBytes={pdfBytes}
                onPageClick={(payload) => void handlePdfClick(payload)}
              />
            ) : (
              <div className="empty-state">
                <Play size={28} />
                <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>
                  No PDF generated yet
                </div>
                <div style={{ maxWidth: 340, fontSize: 13 }}>
                  Edit your starter template on the left and click{" "}
                  <strong>Compile</strong> to generate your PDF preview.
                </div>
              </div>
            )}
          </section>
          </div>
        </main>
      )}

      {modalNode}
      <AISettingsModal
        open={showAISettings}
        initialSettings={aiSettings}
        onClose={() => setShowAISettings(false)}
        onSaved={(updated) => setAiSettings(updated)}
        onOpenLocalGuide={() => navigateTo("/guide/local-model")}
      />
    </div>
  );
}

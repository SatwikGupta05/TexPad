import { useEffect, useRef, useState } from "react";
import {
  Bot,
  Check,
  ChevronDown,
  ChevronUp,
  Loader2,
  RotateCcw,
  Send,
  Settings2,
  Trash2,
  X
} from "lucide-react";
import type { AIProposedEdit, AISettings } from "./types";

export interface EditorChatEditEntry extends AIProposedEdit {
  status: "pending" | "applied" | "dismissed" | "reverted";
  previousCode?: string;
}

export interface EditorChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  file?: string;
  edits?: EditorChatEditEntry[];
  meta?: string;
}

interface EditorChatBoxProps {
  activeFilePath: string;
  aiSettings: AISettings | null;
  messages: EditorChatMessage[];
  sending: boolean;
  chatError: string | null;
  chatHeight: number;
  onStartResize: (e: React.PointerEvent<HTMLDivElement>) => void;
  onResetHeight: () => void;
  onSend: (instruction: string) => Promise<void>;
  onApproveEdit: (
    messageId: string,
    editIndex: number,
    file: string,
    edit: EditorChatEditEntry,
    compileAfter: boolean
  ) => Promise<void>;
  onDismissEdit: (messageId: string, editIndex: number) => void;
  onUndoEdit: (
    messageId: string,
    editIndex: number,
    file: string,
    previousCode: string
  ) => Promise<void>;
  onClearChat: () => void;
  onOpenSettings: () => void;
}

export default function EditorChatBox({
  activeFilePath,
  aiSettings,
  messages,
  sending,
  chatError,
  chatHeight,
  onStartResize,
  onResetHeight,
  onSend,
  onApproveEdit,
  onDismissEdit,
  onUndoEdit,
  onClearChat,
  onOpenSettings
}: EditorChatBoxProps) {
  const [expanded, setExpanded] = useState<boolean>(true);
  const [input, setInput] = useState<string>("");
  const feedRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (feedRef.current) {
      feedRef.current.scrollTop = feedRef.current.scrollHeight;
    }
  }, [messages.length, chatError, expanded]);

  const activeModelLabel =
    aiSettings?.mode === "local"
      ? aiSettings.local_model || "Local (unconfigured)"
      : aiSettings
      ? `${aiSettings.cloud_provider} · ${aiSettings.cloud_model}`
      : "AI";

  const submit = async () => {
    const trimmed = input.trim();
    if (!trimmed || sending || !activeFilePath) return;
    setInput("");
    setExpanded(true);
    await onSend(trimmed);
  };

  return (
    <div
      className="editor-chat-dock"
      style={expanded ? { height: chatHeight } : undefined}
    >
      {expanded && (
        <div
          className="pane-resizer-y"
          onPointerDown={onStartResize}
          onDoubleClick={onResetHeight}
          title="Drag to resize AI chat panel (double-click to reset)"
          role="separator"
          aria-orientation="horizontal"
        />
      )}
      <div className="editor-chat-header">
        <button
          type="button"
          className="editor-chat-toggle"
          onClick={() => setExpanded((v) => !v)}
        >
          <Bot size={14} />
          <span>AI Code Assistant</span>
          {activeFilePath && (
            <span className="editor-chat-pill">{activeFilePath}</span>
          )}
          <span className="editor-chat-model">{activeModelLabel}</span>
          {expanded ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
        </button>

        <div className="editor-chat-header-actions">
          {messages.length > 0 && (
            <button
              type="button"
              className="btn-ghost btn-sm"
              title="Clear chat session (resets context)"
              onClick={onClearChat}
            >
              <Trash2 size={12} />
            </button>
          )}
          <button
            type="button"
            className="btn-ghost btn-sm"
            title="AI Settings"
            onClick={onOpenSettings}
          >
            <Settings2 size={13} />
          </button>
        </div>
      </div>

      {expanded && (
        <>
          <div ref={feedRef} className="editor-chat-feed">
            {messages.length === 0 && !chatError && (
              <div className="editor-chat-empty">
                Ask AI to review, explain, or propose exact edits for{" "}
                <code>{activeFilePath || "your file"}</code>. You approve every
                change before it is applied.
              </div>
            )}

            {messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`editor-chat-msg ${
                    msg.role === "user" ? "is-user" : "is-assistant"
                  }`}
                >
                  <div className="editor-chat-msg-top">
                    <span className="editor-chat-role">
                      {msg.role === "user" ? "You" : "TexPad AI"}
                    </span>
                    {msg.meta && (
                      <span className="editor-chat-meta">{msg.meta}</span>
                    )}
                  </div>
                  <div className="editor-chat-text">{msg.content}</div>

                  {msg.edits &&
                    msg.edits.length > 0 &&
                    msg.file &&
                    msg.edits.map((edit, idx) => (
                      <div key={idx} className="editor-proposed-edit">
                        <div className="editor-proposed-head">
                          <span className="editor-chat-pill">{edit.location}</span>
                          <span className="editor-proposed-status">
                            {edit.status === "pending"
                              ? "Awaiting your approval"
                              : edit.status === "applied"
                              ? "Applied"
                              : edit.status === "reverted"
                              ? "Reverted"
                              : "Dismissed"}
                          </span>
                        </div>

                        {edit.status !== "dismissed" && (
                          <div className="editor-diff-stack">
                            {edit.target !== "__APPEND_BEFORE_END__" &&
                              edit.target !== "__FULL_DOCUMENT__" && (
                                <div className="editor-diff-block is-remove">
                                  <span className="editor-diff-label">Replace</span>
                                  <pre>{edit.target}</pre>
                                </div>
                              )}
                            <div className="editor-diff-block is-add">
                              <span className="editor-diff-label">
                                {edit.target === "__APPEND_BEFORE_END__"
                                  ? "Insert"
                                  : edit.target === "__FULL_DOCUMENT__"
                                  ? "Updated Document"
                                  : "With"}
                              </span>
                              <pre>{edit.replacement}</pre>
                            </div>
                          </div>
                        )}

                        <div className="editor-chat-edit-bar">
                          {edit.status === "pending" && (
                            <>
                              <button
                                type="button"
                                className="btn btn-sm"
                                title="Add this edit to the .tex file without compiling"
                                onClick={() =>
                                  void onApproveEdit(
                                    msg.id,
                                    idx,
                                    msg.file!,
                                    edit,
                                    false
                                  )
                                }
                              >
                                <Check size={12} />
                                Approve
                              </button>
                              <button
                                type="button"
                                className="btn btn-primary btn-sm"
                                title="Add this edit to the .tex file and compile PDF"
                                onClick={() =>
                                  void onApproveEdit(
                                    msg.id,
                                    idx,
                                    msg.file!,
                                    edit,
                                    true
                                  )
                                }
                              >
                                <Check size={12} />
                                Approve &amp; Compile
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm"
                                onClick={() => onDismissEdit(msg.id, idx)}
                              >
                                <X size={12} />
                                Dismiss
                              </button>
                            </>
                          )}

                          {edit.status === "applied" &&
                            edit.previousCode !== undefined && (
                              <button
                                type="button"
                                className="btn btn-sm"
                                onClick={() =>
                                  void onUndoEdit(
                                    msg.id,
                                    idx,
                                    msg.file!,
                                    edit.previousCode!
                                  )
                                }
                              >
                                <RotateCcw size={12} />
                                Undo Edit
                              </button>
                            )}
                        </div>
                      </div>
                    ))}
                </div>
              ))}

              {chatError && (
                <div className="editor-chat-error" role="alert">
                  <span>{chatError}</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={onOpenSettings}
                  >
                    AI Settings
                  </button>
                </div>
              )}
          </div>

          <form
            className="editor-chat-form"
            onSubmit={(e) => {
              e.preventDefault();
              void submit();
            }}
          >
            <textarea
              className="editor-chat-input"
              rows={2}
              disabled={!activeFilePath || sending}
              placeholder={
                activeFilePath
                  ? `Ask AI about ${activeFilePath} or request an edit to review...`
                  : "Select a .tex file to chat with AI..."
              }
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void submit();
                }
              }}
            />
            <button
              type="submit"
              className="btn btn-primary editor-chat-send"
              disabled={!input.trim() || !activeFilePath || sending}
              title="Send instruction (Enter)"
            >
              {sending ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <Send size={14} />
              )}
              {sending ? "Thinking..." : "Send"}
            </button>
          </form>
        </>
      )}
    </div>
  );
}

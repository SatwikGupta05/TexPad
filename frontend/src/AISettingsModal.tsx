import { useEffect, useState } from "react";
import { BookOpen, Bot, CheckCircle2, AlertTriangle, Loader2, Shield, X } from "lucide-react";
import { testCloudKey, updateAISettings } from "./api";
import type { AIMode, AISettings, CloudProvider } from "./types";

interface AISettingsModalProps {
  open: boolean;
  initialSettings: AISettings | null;
  onClose: () => void;
  onSaved: (settings: AISettings) => void;
  onOpenLocalGuide: () => void;
}

const DEFAULT_TOKENROUTER_URL = "https://api.tokenrouter.io/v1";

const CLOUD_MODELS: Record<CloudProvider, string[]> = {
  openai: ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"],
  anthropic: [
    "claude-3-5-haiku-latest",
    "claude-3-5-sonnet-latest",
    "claude-sonnet-4-0"
  ],
  gemini: ["gemini-2.5-flash", "gemini-2.5-pro"],
  tokenrouter: [
    "openai/gpt-5-mini",
    "openai/gpt-4o-mini",
    "anthropic/claude-3-5-sonnet-latest",
    "google/gemini-2.5-flash"
  ]
};

export default function AISettingsModal({
  open,
  initialSettings,
  onClose,
  onSaved,
  onOpenLocalGuide
}: AISettingsModalProps) {
  const [mode, setMode] = useState<AIMode>("cloud");
  const [cloudProvider, setCloudProvider] = useState<CloudProvider>("openai");
  const [cloudModel, setCloudModel] = useState<string>("gpt-4o-mini");
  const [cloudBaseUrl, setCloudBaseUrl] = useState<string>(DEFAULT_TOKENROUTER_URL);
  const [cloudApiKey, setCloudApiKey] = useState<string>("");
  const [clearCloudKey, setClearCloudKey] = useState<boolean>(false);

  const [localUrl, setLocalUrl] = useState<string>("");
  const [localModel, setLocalModel] = useState<string>("");
  const [localToken, setLocalToken] = useState<string>("");
  const [clearLocalToken, setClearLocalToken] = useState<boolean>(false);
  const [localContextTokens, setLocalContextTokens] = useState<number>(4096);

  const [saving, setSaving] = useState<boolean>(false);
  const [testingKey, setTestingKey] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [keyTestResult, setKeyTestResult] = useState<{
    ok: boolean;
    message: string;
  } | null>(null);
  const [healthMessage, setHealthMessage] = useState<{
    ok: boolean;
    message: string;
    models: string[];
  } | null>(null);

  useEffect(() => {
    if (!open || !initialSettings) return;
    setMode(initialSettings.mode);
    setCloudProvider(initialSettings.cloud_provider);
    setCloudModel(initialSettings.cloud_model);
    setCloudBaseUrl(initialSettings.cloud_base_url || DEFAULT_TOKENROUTER_URL);
    setCloudApiKey("");
    setClearCloudKey(false);

    setLocalUrl(initialSettings.local_url);
    setLocalModel(initialSettings.local_model);
    setLocalToken("");
    setClearLocalToken(false);
    setLocalContextTokens(initialSettings.local_context_tokens);

    setError(null);
    setKeyTestResult(null);
    setHealthMessage(initialSettings.health_check);
  }, [open, initialSettings]);

  if (!open) return null;

  const handleProviderChange = (nextProvider: CloudProvider) => {
    setCloudProvider(nextProvider);
    setKeyTestResult(null);
    const defaults = CLOUD_MODELS[nextProvider];
    if (!defaults.includes(cloudModel)) {
      setCloudModel(defaults[0]);
    }
    if (nextProvider === "tokenrouter" && !cloudBaseUrl.trim()) {
      setCloudBaseUrl(DEFAULT_TOKENROUTER_URL);
    }
  };

  const handleTestKey = async () => {
    setTestingKey(true);
    setError(null);
    setKeyTestResult(null);
    try {
      const res = await testCloudKey({
        cloud_provider: cloudProvider,
        cloud_base_url:
          cloudProvider === "tokenrouter"
            ? cloudBaseUrl.trim() || DEFAULT_TOKENROUTER_URL
            : "",
        cloud_api_key: cloudApiKey.trim() || undefined
      });
      setKeyTestResult({ ok: res.ok, message: res.message });
    } catch (err) {
      setKeyTestResult({
        ok: false,
        message:
          err instanceof Error
            ? `API key is not working: ${err.message}`
            : "API key is not working: failed to reach server."
      });
    } finally {
      setTestingKey(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setHealthMessage(null);

    try {
      const updated = await updateAISettings({
        mode,
        cloud_provider: cloudProvider,
        cloud_model: cloudModel,
        cloud_base_url:
          cloudProvider === "tokenrouter"
            ? cloudBaseUrl.trim() || DEFAULT_TOKENROUTER_URL
            : "",
        cloud_api_key: cloudApiKey.trim() || undefined,
        clear_cloud_key: clearCloudKey,
        local_url: localUrl.trim(),
        local_model: localModel.trim(),
        local_token: localToken.trim() || undefined,
        clear_local_token: clearLocalToken,
        local_context_tokens: Number(localContextTokens) || 4096
      });
      setCloudApiKey("");
      setLocalToken("");
      setClearCloudKey(false);
      setClearLocalToken(false);
      setHealthMessage(updated.health_check);
      onSaved(updated);
      if (mode === "cloud") {
        onClose();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save AI settings.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form
        className="modal-card ai-modal-card"
        onClick={(e) => e.stopPropagation()}
        onSubmit={(e) => void handleSubmit(e)}
      >
        <div className="ai-modal-header">
          <div className="ai-modal-title">
            <Bot size={18} />
            <div>
              <h3>AI Assistant Settings</h3>
              <span>
                Usage count: {initialSettings?.usage_count ?? 0} request
                {(initialSettings?.usage_count ?? 0) === 1 ? "" : "s"}
              </span>
            </div>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            <X size={15} />
          </button>
        </div>

        {/* Mode Switcher */}
        <div className="ai-mode-toggle" role="radiogroup" aria-label="AI Mode">
          <button
            type="button"
            className={`ai-mode-btn ${mode === "cloud" ? "is-active" : ""}`}
            onClick={() => setMode("cloud")}
          >
            Cloud model
          </button>
          <button
            type="button"
            className={`ai-mode-btn ${mode === "local" ? "is-active" : ""}`}
            onClick={() => setMode("local")}
          >
            Local model (advanced)
          </button>
        </div>

        {error && (
          <div className="ai-alert" role="alert">
            <AlertTriangle size={14} />
            <span>{error}</span>
          </div>
        )}

        {healthMessage && (
          <div className="ai-alert">
            {healthMessage.ok ? (
              <CheckCircle2 size={14} />
            ) : (
              <AlertTriangle size={14} />
            )}
            <span>{healthMessage.message}</span>
          </div>
        )}

        {mode === "cloud" ? (
          <div className="ai-form-fields">
            <label className="ai-field">
              <span>Provider</span>
              <select
                className="text-input"
                value={cloudProvider}
                onChange={(e) =>
                  handleProviderChange(e.target.value as CloudProvider)
                }
              >
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
                <option value="gemini">Google Gemini</option>
                <option value="tokenrouter">TokenRouter</option>
              </select>
            </label>

            {cloudProvider === "tokenrouter" && (
              <label className="ai-field">
                <span>Base URL (https://)</span>
                <input
                  type="url"
                  className="text-input"
                  placeholder="https://api.tokenrouter.io/v1"
                  value={cloudBaseUrl}
                  onChange={(e) => setCloudBaseUrl(e.target.value)}
                />
              </label>
            )}

            <label className="ai-field">
              <span>Model</span>
              {cloudProvider === "tokenrouter" ? (
                <>
                  <input
                    type="text"
                    list="tokenrouter-models"
                    className="text-input"
                    placeholder="e.g. openai/gpt-5-mini"
                    value={cloudModel}
                    onChange={(e) => setCloudModel(e.target.value)}
                  />
                  <datalist id="tokenrouter-models">
                    {CLOUD_MODELS.tokenrouter.map((m) => (
                      <option key={m} value={m} />
                    ))}
                  </datalist>
                </>
              ) : (
                <select
                  className="text-input"
                  value={cloudModel}
                  onChange={(e) => setCloudModel(e.target.value)}
                >
                  {CLOUD_MODELS[cloudProvider].map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              )}
            </label>

            <label className="ai-field">
              <div className="ai-field-row">
                <span>API Key (BYOK)</span>
                {initialSettings?.has_cloud_key && !clearCloudKey && (
                  <span className="status-pill solid" style={{ fontSize: 11, padding: "2px 8px" }}>
                    Encrypted & saved
                  </span>
                )}
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <input
                  type="password"
                  className="text-input"
                  style={{ flex: 1 }}
                  placeholder={
                    initialSettings?.has_cloud_key && !clearCloudKey
                      ? "Leave blank to keep existing key"
                      : cloudProvider === "tokenrouter"
                      ? "Enter your TokenRouter key (tr_...)"
                      : "Enter your provider API key"
                  }
                  value={cloudApiKey}
                  onChange={(e) => {
                    setCloudApiKey(e.target.value);
                    setClearCloudKey(false);
                    setKeyTestResult(null);
                  }}
                />
                <button
                  type="button"
                  className="btn"
                  disabled={testingKey}
                  onClick={() => void handleTestKey()}
                >
                  {testingKey && <Loader2 size={13} className="spin" />}
                  {testingKey ? "Testing..." : "Test Key"}
                </button>
              </div>
              {keyTestResult && (
                <div
                  className={`ai-key-status ${keyTestResult.ok ? "is-ok" : "is-fail"}`}
                  role="status"
                >
                  {keyTestResult.ok ? (
                    <CheckCircle2 size={14} />
                  ) : (
                    <AlertTriangle size={14} />
                  )}
                  <span>{keyTestResult.message}</span>
                </div>
              )}
              {initialSettings?.has_cloud_key && !clearCloudKey && (
                <button
                  type="button"
                  className="ai-link-btn"
                  onClick={() => setClearCloudKey(true)}
                >
                  Remove saved key
                </button>
              )}
            </label>

            <div className="ai-privacy-box">
              <Shield size={14} />
              <span>
                Your key and project files are saved only in your browser on this
                device — never stored on the server. Only the active section and
                prompt are relayed to <strong>{cloudProvider}</strong>.
              </span>
            </div>
          </div>
        ) : (
          <div className="ai-form-fields">
            <div className="ai-guide-bar">
              <span>Connect your own OpenAI-compatible HTTPS tunnel.</span>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  onClose();
                  onOpenLocalGuide();
                }}
              >
                <BookOpen size={13} />
                Local model guide
              </button>
            </div>

            <label className="ai-field">
              <span>Tunnel URL (https:// only)</span>
              <input
                type="url"
                className="text-input"
                placeholder="https://llm.yourdomain.com"
                value={localUrl}
                onChange={(e) => setLocalUrl(e.target.value)}
              />
            </label>

            <label className="ai-field">
              <div className="ai-field-row">
                <span>Bearer Token</span>
                {initialSettings?.has_local_token && !clearLocalToken && (
                  <span className="status-pill solid" style={{ fontSize: 11, padding: "2px 8px" }}>
                    Encrypted & saved
                  </span>
                )}
              </div>
              <input
                type="password"
                className="text-input"
                placeholder={
                  initialSettings?.has_local_token && !clearLocalToken
                    ? "Leave blank to keep existing token"
                    : "Enter your tunnel bearer token"
                }
                value={localToken}
                onChange={(e) => {
                  setLocalToken(e.target.value);
                  setClearLocalToken(false);
                }}
              />
              {initialSettings?.has_local_token && !clearLocalToken && (
                <button
                  type="button"
                  className="ai-link-btn"
                  onClick={() => setClearLocalToken(true)}
                >
                  Remove saved token
                </button>
              )}
            </label>

            <div className="ai-two-col">
              <label className="ai-field">
                <span>Model Name</span>
                <input
                  type="text"
                  className="text-input"
                  placeholder="e.g. llama3.1:8b"
                  value={localModel}
                  onChange={(e) => setLocalModel(e.target.value)}
                />
              </label>

              <label className="ai-field">
                <span>Context Size (tokens)</span>
                <input
                  type="number"
                  min={256}
                  max={200000}
                  step={256}
                  className="text-input"
                  value={localContextTokens}
                  onChange={(e) =>
                    setLocalContextTokens(Number(e.target.value))
                  }
                />
              </label>
            </div>

            {healthMessage?.models && healthMessage.models.length > 0 && (
              <div className="ai-model-chips">
                <span>Detected models:</span>
                {healthMessage.models.slice(0, 6).map((m) => (
                  <button
                    key={m}
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setLocalModel(m)}
                  >
                    {m}
                  </button>
                ))}
              </div>
            )}

            <div className="ai-privacy-box">
              <Shield size={14} />
              <span>
                Your document text is{" "}
                <strong>not sent to a third-party AI company</strong>. Your
                tunnel token stays in your browser on this device and is never
                saved on the server.
              </span>
            </div>
          </div>
        )}

        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>
            Close
          </button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving && <Loader2 size={14} className="spin" />}
            {mode === "local" ? "Save & Check /v1/models" : "Save Settings"}
          </button>
        </div>
      </form>
    </div>
  );
}

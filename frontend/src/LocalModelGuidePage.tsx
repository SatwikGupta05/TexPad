import { ArrowLeft, Lock, Server, Shield, Terminal } from "lucide-react";

interface LocalModelGuidePageProps {
  onBack: () => void;
}

export default function LocalModelGuidePage({
  onBack
}: LocalModelGuidePageProps) {
  return (
    <div className="mono-home-scroll">
      <header className="mono-header">
        <div className="mono-brand">
          <span className="mono-brand-mark">T</span>
          <span>TexPad · Local Model Guide</span>
        </div>
        <button type="button" className="btn btn-mono-outline btn-sm" onClick={onBack}>
          <ArrowLeft size={14} />
          Back to TexPad
        </button>
      </header>

      <main className="guide-main">
        <div className="guide-hero">
          <span className="section-kicker">Stage 2b · Advanced Setup</span>
          <h1>Connect your own local model over HTTPS</h1>
          <p>
            Run an OpenAI-compatible model on your own machine (Ollama, LM Studio,
            or vLLM), expose it behind an authenticated <code>https://</code>{" "}
            tunnel, and connect it to TexPad.
          </p>
        </div>

        <div className="guide-privacy-callout">
          <Shield size={18} />
          <div>
            <strong>Privacy note</strong>
            <p>
              In Local model mode, your document text is{" "}
              <strong>not sent to a third-party AI company</strong>—requests go
              directly to the tunnel URL you configure. Because traffic travels
              through your chosen tunnel provider, we describe this accurately
              rather than claiming it is &ldquo;fully private&rdquo;.
            </p>
          </div>
        </div>

        <section className="guide-steps">
          <article className="guide-card">
            <div className="guide-step-num">01</div>
            <div className="guide-card-body">
              <div className="guide-card-title">
                <Server size={16} />
                <h3>Start a local OpenAI-compatible server</h3>
              </div>
              <p>
                Ensure your local runtime exposes <code>/v1/models</code> and{" "}
                <code>/v1/chat/completions</code> on localhost (for example
                Ollama on port <code>11434</code> or LM Studio on{" "}
                <code>1234</code>).
              </p>
              <pre className="guide-pre">ollama serve
ollama pull llama3.1:8b</pre>
            </div>
          </article>

          <article className="guide-card">
            <div className="guide-step-num">02</div>
            <div className="guide-card-body">
              <div className="guide-card-title">
                <Lock size={16} />
                <h3>Require a Bearer token in front of the server</h3>
              </div>
              <p>
                Never expose an unauthenticated tunnel to the internet. Place a
                lightweight reverse proxy (such as Caddy or nginx) in front of
                your local model that verifies an{" "}
                <code>Authorization: Bearer &lt;token&gt;</code> header before
                forwarding requests.
              </p>
              <pre className="guide-pre">{`llm.yourdomain.com {
  @unauthorized not header Authorization "Bearer YOUR_LONG_RANDOM_TOKEN"
  respond @unauthorized 401
  reverse_proxy 127.0.0.1:11434
}`}</pre>
            </div>
          </article>

          <article className="guide-card">
            <div className="guide-step-num">03</div>
            <div className="guide-card-body">
              <div className="guide-card-title">
                <Terminal size={16} />
                <h3>Expose it via an HTTPS tunnel</h3>
              </div>
              <p>
                Point a tunnel such as Cloudflare Tunnel (<code>cloudflared</code>)
                to your authenticated proxy. TexPad enforces{" "}
                <code>https://</code> only and rejects <code>localhost</code>,
                private IPs (<code>10.x</code>, <code>172.16.x</code>,{" "}
                <code>192.168.x</code>), and loopback addresses on the server.
              </p>
              <pre className="guide-pre">cloudflared tunnel run my-texpad-llm</pre>
            </div>
          </article>

          <article className="guide-card">
            <div className="guide-step-num">04</div>
            <div className="guide-card-body">
              <div className="guide-card-title">
                <Shield size={16} />
                <h3>Save in AI Settings &amp; set your Context Size</h3>
              </div>
              <p>
                Open <strong>AI Settings → Local model (advanced)</strong>, paste
                your <code>https://</code> tunnel URL and bearer token, set your
                model&apos;s context window (for example <code>4096</code> or{" "}
                <code>8192</code>), and click{" "}
                <strong>Save &amp; Check /v1/models</strong>. TexPad trims every
                prompt dynamically to fit your configured context size while
                reserving space for the reply.
              </p>
            </div>
          </article>
        </section>
      </main>
    </div>
  );
}

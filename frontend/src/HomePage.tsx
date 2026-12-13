import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Bot,
  ChevronDown,
  Cpu,
  FileCheck2,
  FileText,
  FolderPlus,
  Image as ImageIcon,
  Layers,
  Loader2,
  Sparkles,
  Terminal,
  Trash2,
  Zap
} from "lucide-react";
import ShatterButton from "./ShatterButton";
import type { ProjectSummary } from "./types";

interface HomePageProps {
  projects: ProjectSummary[];
  loading: boolean;
  creating: boolean;
  error: string | null;
  onDismissError: () => void;
  onOpenProject: (projectId: string) => void;
  onStartWriting: () => void;
  onOpenNewProjectModal: () => void;
  onDeleteProject: (project: ProjectSummary) => void;
}

type NotchMode = "idle" | "simple" | "ai" | "preview";

interface ShowcaseSlide {
  id: Exclude<NotchMode, "idle">;
  label: string;
  tag: string;
  title: string;
  description: string;
  codeLines: string[];
  aiNote: string;
  pdfHeading: string;
  pdfEquation: string;
}

const SHOWCASE_SLIDES: ShowcaseSlide[] = [
  {
    id: "simple",
    label: "Simple & Easy",
    tag: "01 · Effortless Workflow",
    title: "Start writing in seconds, not hours.",
    description:
      "Every project begins with a clean article template, structured file tree, and automatic figure filename sanitizing. No complex setup or menu clutter.",
    codeLines: [
      "\\documentclass[11pt]{article}",
      "\\title{Unified Field Notes}",
      "\\begin{document}",
      "\\maketitle",
      "\\section{Introduction}",
      "Write clearly without distractions."
    ],
    aiNote: "Starter template + figures/ ready",
    pdfHeading: "1 Introduction",
    pdfEquation: "E = mc²"
  },
  {
    id: "ai",
    label: "AI Integration",
    tag: "02 · Built-in Intelligence",
    title: "AI integration that understands your TeX.",
    description:
      "Designed for smart compile-error explanations, targeted fix suggestions, and clean drafting assistance — supporting both cloud keys and private local models.",
    codeLines: [
      "\\begin{equation}",
      "  \\int_0^\\infty e^{-x^2}\\,dx = \\frac{\\sqrt{\\pi}}{2}",
      "\\end{equation}",
      "% AI Suggestion (Line 14):",
      "% Add \\usepackage{amsmath} for align",
      "% Context trimmed cleanly before send"
    ],
    aiNote: "AI Fix · Line 14 explained cleanly",
    pdfHeading: "Theorem 1.1",
    pdfEquation: "∫₀^∞ e^(−x²) dx = √π / 2"
  },
  {
    id: "preview",
    label: "Live Preview",
    tag: "03 · Instant Feedback",
    title: "Click Compile. Inspect your PDF inline.",
    description:
      "Render crisp multi-page PDFs right beside your code without automatic file downloads. Click any error badge to jump straight to that line.",
    codeLines: [
      "\\begin{figure}[htbp]",
      "  \\centering",
      "  \\includegraphics[width=0.8\\linewidth]{figures/plot.png}",
      "  \\caption{Convergence across iterations}",
      "\\end{figure}"
    ],
    aiNote: "Compiled in 770 ms · 0 errors",
    pdfHeading: "Figure 1: Convergence",
    pdfEquation: "lim (n→∞) εₙ = 0"
  }
];

const FAQS = [
  {
    q: "Why is TexPad so easy to use compared to traditional LaTeX editors?",
    a: "Traditional editors overwhelm you with cluttered toolbars, giant log consoles, and boilerplate setup. TexPad gives you a calm monochrome workspace with resizable panes, a live Sections outline in the sidebar, modern 1-inch margins applied automatically by default for standard document classes, and an inline multi-page PDF preview with no forced downloads."
  },
  {
    q: "How does the built-in AI assistant edit my LaTeX code?",
    a: "The AI chat box below the editor reads your active document (sending the system prompt once per session to save tokens) and suggests targeted edits instead of silently overwriting your file. Every suggestion includes Approve, Approve & Compile, Dismiss, and Undo controls so you always own the final document."
  },
  {
    q: "Which AI providers and local models are supported?",
    a: "Bring your own API key for OpenAI, Anthropic, Gemini, or TokenRouter (with configurable base URL and a built-in Test Key button), or connect a private local model such as Ollama or LM Studio over an HTTPS tunnel using the step-by-step Local Model Guide. Your projects, figures, and credentials stay locally in your browser on your own device — never saved on the server."
  },
  {
    q: "Can I jump between the PDF preview, sections, and LaTeX source?",
    a: "Yes. Click anywhere on the rendered PDF preview to jump your editor cursor to that exact line via SyncTeX, or click any heading in the sidebar Sections outline to navigate long papers instantly."
  },
  {
    q: "How does TexPad handle images and figures?",
    a: "Upload PNG, JPG, or PDF files into figures/. TexPad validates file contents (not just extensions), sanitizes filenames for LaTeX compatibility, lets you rename or delete figures directly from the sidebar, and inserts ready-to-use \\begin{figure} blocks—supporting both figures/name.png and bare name.png paths."
  },
  {
    q: "Do compile errors dump giant raw logs?",
    a: "Never. TexPad parses compiler output into concise, line-numbered cards that jump straight to the failing line, and you can send trimmed error context to your configured AI model for a quick explanation and fix."
  }
];

function formatUpdatedAt(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Recently";
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit"
  });
}

function StaggerText({ text, className = "" }: { text: string; className?: string }) {
  const words = text.split(" ");
  return (
    <span className={`stagger-heading ${className}`}>
      {words.map((word, idx) => (
        <span
          key={`${word}-${idx}`}
          className="stagger-word"
          style={{ animationDelay: `${idx * 45}ms` }}
        >
          {word}
          {idx < words.length - 1 ? "\u00A0" : ""}
        </span>
      ))}
    </span>
  );
}

export default function HomePage({
  projects,
  loading,
  creating,
  error,
  onDismissError,
  onOpenProject,
  onStartWriting,
  onOpenNewProjectModal,
  onDeleteProject
}: HomePageProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLElement>(null);
  const pillRef = useRef<HTMLDivElement>(null);

  const [notchMode, setNotchMode] = useState<NotchMode>("idle");
  const [notchHover, setNotchHover] = useState<boolean>(false);
  const [activeSlide, setActiveSlide] = useState<number>(0);
  const [openFaq, setOpenFaq] = useState<number | null>(0);
  const [stageProgress, setStageProgress] = useState<number>(0);

  // Scroll-driven parallax CSS variables & 3D stage progress
  useEffect(() => {
    const el = rootRef.current;
    if (!el) return;

    let rafId: number | null = null;
    const updateScrollVars = () => {
      rafId = null;
      const scrollY = el.scrollTop;
      el.style.setProperty("--scroll-y", `${scrollY}`);

      if (stageRef.current) {
        const rect = stageRef.current.getBoundingClientRect();
        const vh = window.innerHeight || 800;
        const raw = (vh - rect.top) / (vh * 0.95);
        const clamped = Math.max(0, Math.min(1, raw));
        setStageProgress(clamped);
      }
    };

    const onScroll = () => {
      if (rafId === null) {
        rafId = requestAnimationFrame(updateScrollVars);
      }
    };

    updateScrollVars();
    el.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll, { passive: true });

    return () => {
      el.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      if (rafId !== null) cancelAnimationFrame(rafId);
    };
  }, []);

  // IntersectionObserver for `.reveal` elements
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const targets = root.querySelectorAll<HTMLElement>(".reveal");
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      targets.forEach((node) => node.setAttribute("data-revealed", "true"));
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.setAttribute("data-revealed", "true");
            observer.unobserve(entry.target);
          }
        });
      },
      { root, threshold: 0.05 }
    );

    targets.forEach((t) => {
      if (t.getAttribute("data-revealed") !== "true") {
        observer.observe(t);
      }
    });
    return () => observer.disconnect();
  }, [projects.length]);

  const handlePillPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const pill = pillRef.current;
    if (!pill) return;
    const rect = pill.getBoundingClientRect();
    const nx = (e.clientX - rect.left) / rect.width - 0.5;
    const ny = (e.clientY - rect.top) / rect.height - 0.5;
    pill.style.setProperty("--yaw", `${(nx * 10).toFixed(2)}deg`);
    pill.style.setProperty("--pitch", `${(-ny * 10).toFixed(2)}deg`);
    pill.style.setProperty("--lx", `${((nx + 0.5) * 100).toFixed(1)}%`);
    pill.style.setProperty("--ly", `${((ny + 0.5) * 100).toFixed(1)}%`);
  };

  const handlePillPointerLeave = () => {
    const pill = pillRef.current;
    if (!pill) return;
    pill.style.setProperty("--yaw", "0deg");
    pill.style.setProperty("--pitch", "0deg");
  };

  const currentSlide = SHOWCASE_SLIDES[activeSlide];
  const isNotchExpanded = notchHover || notchMode !== "idle";

  const scrollToSection = (id: string) => {
    const target = rootRef.current?.querySelector(`#${id}`);
    target?.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <div ref={rootRef} className="mono-home-scroll">
      {/* Persistent Floating Dynamic Notch */}
      <div className="notch-anchor">
        <div
          id="texpad-notch"
          className={`live-notch ${isNotchExpanded ? "is-expanded" : ""}`}
          onMouseEnter={() => setNotchHover(true)}
          onMouseLeave={() => setNotchHover(false)}
          onClick={() =>
            setNotchMode((m) => (m === "idle" ? "ai" : "idle"))
          }
          role="button"
          tabIndex={0}
          aria-label="TexPad status notch"
        >
          <div className="notch-inner">
            <span className="notch-dot" />
            <span className="notch-brand">TexPad</span>
            <span className="notch-divider" />
            <span className="notch-status">
              {notchMode === "ai"
                ? "AI Integration Ready"
                : notchMode === "simple"
                ? "Simple & Distraction-Free"
                : notchMode === "preview"
                ? "PDF Synced · 770 ms"
                : isNotchExpanded
                ? "Click Start Writing →"
                : "Ready"}
            </span>
          </div>
        </div>
      </div>

      {/* Minimalist Header */}
      <header className="mono-header">
        <div className="mono-brand">
          <span className="mono-brand-mark">T</span>
          <span>TexPad</span>
        </div>

        <nav className="mono-nav">
          <button
            type="button"
            className="mono-nav-link"
            onClick={() => scrollToSection("features")}
          >
            Features
          </button>
          <button
            type="button"
            className="mono-nav-link"
            onClick={() => scrollToSection("projects")}
          >
            Projects
          </button>
          <button
            type="button"
            className="mono-nav-link"
            onClick={() => scrollToSection("faq")}
          >
            FAQ
          </button>
          <button
            type="button"
            className="btn btn-mono-primary btn-sm"
            onClick={onStartWriting}
            disabled={loading || creating}
          >
            {projects.length > 0 ? "Open Editor" : "Start Writing"}
          </button>
        </nav>
      </header>

      {error && (
        <div className="mono-banner-error" role="alert">
          <span>{error}</span>
          <button
            type="button"
            className="btn btn-mono-ghost btn-sm"
            onClick={onDismissError}
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Hero Stage with Parallax Props */}
      <section className="mono-hero">
        <div className="hero-grid-bg" aria-hidden="true" />

        {/* Parallax Floating Monochrome Props */}
        <div className="parallax-prop prop-1" aria-hidden="true">
          <span>\sum</span>
        </div>
        <div className="parallax-prop prop-2" aria-hidden="true">
          <span>{`{ TeX }`}</span>
        </div>
        <div className="parallax-prop prop-3" aria-hidden="true">
          <Bot size={18} />
          <span>AI</span>
        </div>
        <div className="parallax-prop prop-4" aria-hidden="true">
          <span>\int_0^\infty</span>
        </div>
        <div className="parallax-prop prop-5" aria-hidden="true">
          <span>PDF</span>
        </div>
        <div className="parallax-prop prop-6" aria-hidden="true">
          <span>main.tex</span>
        </div>

        <div className="mono-hero-content">
          <div className="mono-eyebrow">
            <Sparkles size={12} />
            <span>Minimalist LaTeX Studio · Monochrome Edition</span>
          </div>

          <h1 className="mono-hero-title">
            <StaggerText text="Write LaTeX without the friction." />
          </h1>

          <p className="mono-hero-subtitle">
            TexPad makes academic and technical writing <strong>simple and easy</strong>.
            Start from a clean template in one click, manage figures effortlessly,
            inspect PDFs inline, and pair your workflow with <strong>AI integration</strong>{" "}
            for smart error fixes and faster drafting.
          </p>

          {/* Interactive Pointer-Tracking Floating Pill */}
          <div
            ref={pillRef}
            className="hero-floating-pill"
            onPointerMove={handlePillPointerMove}
            onPointerLeave={handlePillPointerLeave}
          >
            <div className="pill-meters" aria-hidden="true">
              <span className="meter-bar" />
              <span className="meter-bar" />
              <span className="meter-bar" />
              <span className="meter-bar" />
            </div>
            <div className="pill-copy">
              <strong>main.tex · Compiled cleanly</strong>
              <span>Simple template · AI-ready · Inline PDF</span>
            </div>
            <span className="pill-badge">0.7s</span>
          </div>

          <div className="mono-hero-actions">
            <ShatterButton
              onClick={onStartWriting}
              disabled={loading || creating}
            >
              {creating ? (
                <Loader2 size={16} className="spin" />
              ) : (
                <ArrowRight size={16} />
              )}
              {projects.length > 0 ? "Continue Latest Project" : "Start Writing"}
            </ShatterButton>

            <button
              type="button"
              className="btn btn-mono-outline hero-cta"
              onClick={onOpenNewProjectModal}
              disabled={creating}
            >
              <FolderPlus size={16} />
              New Blank Project
            </button>
          </div>

          <button
            type="button"
            className="scroll-cue"
            onClick={() => scrollToSection("showcase")}
          >
            <span>Scroll to explore</span>
            <ChevronDown size={15} />
          </button>
        </div>
      </section>

      {/* Scroll-Parallax 3D Interactive Product Showcase */}
      <section ref={stageRef} id="showcase" className="mono-stage-section">
        <div className="stage-header reveal">
          <span className="section-kicker">Interactive Tour</span>
          <h2 className="section-heading">
            One clean workspace. Everything within reach.
          </h2>
          <p className="section-lead">
            Built to feel effortless from your very first document—combining a
            calm monochrome editor, intelligent AI assistance, and instant PDF rendering.
          </p>
        </div>

        <div className="parallax-stage-wrapper">
          {/* Parallax Offset Floating Cards */}
          <div
            className="parallax-floater floater-left"
            style={{
              transform: `translate3d(0, ${(1 - stageProgress) * 44}px, 0)`
            }}
          >
            <Bot size={15} />
            <div>
              <strong>AI Integration</strong>
              <span>{currentSlide.aiNote}</span>
            </div>
          </div>

          <div
            className="parallax-floater floater-right"
            style={{
              transform: `translate3d(0, ${(1 - stageProgress) * -38}px, 0)`
            }}
          >
            <Zap size={15} />
            <div>
              <strong>Simple & Easy</strong>
              <span>Zero-config starter workflow</span>
            </div>
          </div>

          {/* 3D Perspective Mockup Card */}
          <div
            className="stage-mockup"
            style={{
              transform: `perspective(1200px) rotateX(${(1 - stageProgress) * 14}deg) scale(${0.93 + stageProgress * 0.07})`
            }}
          >
            <div className="mockup-chrome">
              <div className="mockup-dots">
                <span />
                <span />
                <span />
              </div>
              <div className="mockup-title">TexPad — {currentSlide.label}</div>
              <div className="mockup-pill">Inline Preview</div>
            </div>

            <div className="mockup-body">
              <div className="mockup-code-col">
                <div className="mockup-col-label">
                  <Terminal size={12} />
                  <span>{currentSlide.tag}</span>
                </div>
                <pre className="mockup-pre">
                  {currentSlide.codeLines.map((line, i) => (
                    <div key={i} className="mockup-code-line">
                      <span className="mockup-ln">{i + 1}</span>
                      <span>{line}</span>
                    </div>
                  ))}
                </pre>
                <p className="mockup-desc">{currentSlide.description}</p>
              </div>

              <div className="mockup-pdf-col">
                <div className="mockup-paper">
                  <div className="mockup-paper-kicker">TexPad Output</div>
                  <h3>{currentSlide.pdfHeading}</h3>
                  <p>
                    Clean typography, crisp equations, and live updates every
                    time you press Compile.
                  </p>
                  <div className="mockup-equation">
                    {currentSlide.pdfEquation}
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* Segmented Slide Switcher */}
          <div className="stage-tabs" role="tablist">
            {SHOWCASE_SLIDES.map((slide, idx) => (
              <button
                key={slide.id}
                type="button"
                role="tab"
                aria-selected={activeSlide === idx}
                className={`stage-tab ${activeSlide === idx ? "is-active" : ""}`}
                onClick={() => {
                  setActiveSlide(idx);
                  setNotchMode(slide.id);
                }}
              >
                {slide.label}
              </button>
            ))}
          </div>
        </div>
      </section>

      {/* Monochrome Feature Bento Grid */}
      <section id="features" className="mono-bento-section">
        <div className="stage-header reveal">
          <span className="section-kicker">Why TexPad</span>
          <h2 className="section-heading">Simple, fast, and AI-ready.</h2>
          <p className="section-lead">
            Every detail is tuned to remove LaTeX friction so you can focus on
            your ideas instead of fighting your tools.
          </p>
        </div>

        <div className="bento-grid">
          <article className="bento-card bento-wide reveal">
            <div className="bento-icon">
              <Sparkles size={18} />
            </div>
            <h3>Simple & Easy to Use</h3>
            <p>
              Create a project and start typing immediately with a clean{" "}
              <code>article</code> template, title block, equation example, and
              bibliography stub. No messy installation hoops or cluttered panels.
            </p>
          </article>

          <article className="bento-card reveal">
            <div className="bento-icon">
              <Bot size={18} />
            </div>
            <h3>AI Integration</h3>
            <p>
              Designed for smart compile-error explanations, targeted fix
              suggestions, and seamless cloud BYOK or private local AI models.
            </p>
          </article>

          <article className="bento-card reveal">
            <div className="bento-icon">
              <Cpu size={18} />
            </div>
            <h3>Line-Numbered Errors</h3>
            <p>
              Skip raw 500-line compiler logs. TexPad extracts exact file and
              line numbers—click any error to jump straight to it.
            </p>
          </article>

          <article className="bento-card reveal">
            <div className="bento-icon">
              <ImageIcon size={18} />
            </div>
            <h3>Effortless Figures</h3>
            <p>
              Upload PNG, JPG, or PDF images under <code>figures/</code> with
              automatic filename sanitizing and one-click{" "}
              <code>\begin&#123;figure&#125;</code> insertion.
            </p>
          </article>

          <article className="bento-card bento-wide reveal">
            <div className="bento-icon">
              <FileCheck2 size={18} />
            </div>
            <h3>Inline Canvas PDF Preview</h3>
            <p>
              Compiled PDFs render directly inside the workspace with crisp
              high-DPI canvas pages and zoom controls—never triggering unwanted
              automatic downloads.
            </p>
          </article>
        </div>
      </section>

      {/* Your Projects Section */}
      <section id="projects" className="mono-projects-section">
        <div className="projects-header reveal">
          <div>
            <span className="section-kicker">Workspace</span>
            <h2 className="section-heading">Your Projects</h2>
          </div>
          <div className="projects-header-actions">
            <span className="mono-count">
              {projects.length} {projects.length === 1 ? "project" : "projects"}
            </span>
            <button
              type="button"
              className="btn btn-mono-primary"
              onClick={onOpenNewProjectModal}
              disabled={creating}
            >
              <FolderPlus size={15} />
              New Project
            </button>
          </div>
        </div>

        {loading ? (
          <div className="mono-empty">
            <Loader2 size={22} className="spin" />
            <span>Loading your projects...</span>
          </div>
        ) : projects.length === 0 ? (
          <div className="mono-empty reveal">
            <Layers size={28} />
            <strong>No projects yet</strong>
            <span>
              Click <strong>Start Writing</strong> to create your first document
              from the starter template.
            </span>
          </div>
        ) : (
          <div className="mono-project-grid">
            {projects.map((proj) => (
              <div
                key={proj.id}
                className="mono-project-card reveal"
                onClick={() => onOpenProject(proj.id)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onOpenProject(proj.id);
                  }
                }}
              >
                <div className="mono-project-top">
                  <div className="mono-project-title" title={proj.name}>
                    <FileText size={16} />
                    <span>{proj.name}</span>
                  </div>
                  <button
                    type="button"
                    className="btn btn-mono-ghost btn-sm"
                    title={`Delete ${proj.name}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      onDeleteProject(proj);
                    }}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>

                <div className="mono-project-meta">
                  <span>Updated {formatUpdatedAt(proj.updated_at)}</span>
                  <span className="mono-pill">
                    {proj.pdf_available
                      ? "PDF Ready"
                      : proj.last_compile_status === "error"
                      ? "Needs Fix"
                      : "Draft"}
                  </span>
                </div>

                <div className="mono-project-footer">
                  <span>
                    Open in Editor <ArrowRight size={14} />
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Sticky Split FAQ Section */}
      <section id="faq" className="mono-faq-section">
        <div className="faq-grid">
          <div className="faq-sticky">
            <span className="section-kicker">FAQ</span>
            <h2 className="section-heading">Questions?</h2>
            <p className="section-lead">
              Everything you need to know about writing, compiling, and using
              TexPad.
            </p>
            <div className="faq-prop" aria-hidden="true">
              <span>{`\\TeX`}</span>
            </div>
          </div>

          <div className="faq-list">
            {FAQS.map((item, idx) => {
              const isOpen = openFaq === idx;
              return (
                <div
                  key={item.q}
                  className={`faq-item reveal ${isOpen ? "is-open" : ""}`}
                >
                  <button
                    type="button"
                    className="faq-trigger"
                    onClick={() => setOpenFaq(isOpen ? null : idx)}
                    aria-expanded={isOpen}
                  >
                    <span>{item.q}</span>
                    <span className="faq-plus">{isOpen ? "×" : "+"}</span>
                  </button>
                  {isOpen && <div className="faq-answer">{item.a}</div>}
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Bottom CTA */}
      <section className="mono-bottom-cta reveal">
        <div className="bottom-cta-card">
          <div className="bottom-cta-badge">T</div>
          <h2>Write your next paper in TexPad.</h2>
          <p>
            Simple, fast, and calm — open a project and see your compiled PDF
            in seconds.
          </p>
          <ShatterButton onClick={onStartWriting} disabled={loading || creating}>
            {projects.length > 0 ? "Open Editor" : "Start Writing"}
            <ArrowRight size={16} />
          </ShatterButton>
        </div>
      </section>

      <footer className="mono-footer">
        <div className="footer-brand">
          <strong>TexPad</strong> · Minimalist LaTeX Studio
        </div>
        <div className="footer-note">
          Pure monochrome workspace · Built for distraction-free writing
        </div>
      </footer>
    </div>
  );
}

import { useEffect, useRef } from "react";
import type { ReactNode } from "react";

interface ShatterButtonProps {
  children: ReactNode;
  onClick: () => void;
  disabled?: boolean;
  className?: string;
}

interface Particle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  size: number;
  alpha: number;
  shade: number;
}

export default function ShatterButton({
  children,
  onClick,
  disabled,
  className = ""
}: ShatterButtonProps) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const particlesRef = useRef<Particle[]>([]);
  const rafRef = useRef<number | null>(null);
  const hoveringRef = useRef<boolean>(false);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap) return;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const pad = 48;
    const syncSize = () => {
      const rect = wrap.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.max(1, Math.floor((rect.width + pad * 2) * dpr));
      canvas.height = Math.max(1, Math.floor((rect.height + pad * 2) * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    syncSize();
    const ro = new ResizeObserver(syncSize);
    ro.observe(wrap);

    const tick = () => {
      const list = particlesRef.current;
      const w = canvas.width / (window.devicePixelRatio || 1);
      const h = canvas.height / (window.devicePixelRatio || 1);
      ctx.clearRect(0, 0, w, h);

      for (let i = list.length - 1; i >= 0; i--) {
        const p = list[i];
        p.x += p.vx;
        p.y += p.vy;
        p.vx *= 0.96;
        p.vy *= 0.96;
        p.alpha -= 0.024;
        if (p.alpha <= 0.02) {
          list.splice(i, 1);
          continue;
        }
        ctx.fillStyle = `rgba(${p.shade}, ${p.shade}, ${p.shade}, ${p.alpha})`;
        ctx.beginPath();
        ctx.roundRect(p.x, p.y, p.size, p.size, 1.5);
        ctx.fill();
      }

      if (list.length > 0 || hoveringRef.current) {
        rafRef.current = requestAnimationFrame(tick);
      } else {
        rafRef.current = null;
      }
    };

    const startLoop = () => {
      if (rafRef.current === null) {
        rafRef.current = requestAnimationFrame(tick);
      }
    };

    const spawnBurst = (clientX: number, clientY: number, count: number) => {
      if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      const rect = wrap.getBoundingClientRect();
      const ox = clientX - rect.left + pad;
      const oy = clientY - rect.top + pad;
      const shades = [10, 45, 115, 190, 245];
      for (let i = 0; i < count; i++) {
        const angle = Math.random() * Math.PI * 2;
        const speed = 0.8 + Math.random() * 2.4;
        particlesRef.current.push({
          x: ox + (Math.random() - 0.5) * 26,
          y: oy + (Math.random() - 0.5) * 14,
          vx: Math.cos(angle) * speed,
          vy: Math.sin(angle) * speed - 0.35,
          size: 2.5 + Math.random() * 3.5,
          alpha: 0.85,
          shade: shades[Math.floor(Math.random() * shades.length)]
        });
      }
      if (particlesRef.current.length > 90) {
        particlesRef.current.splice(0, particlesRef.current.length - 90);
      }
      startLoop();
    };

    const onEnter = (e: MouseEvent) => {
      hoveringRef.current = true;
      spawnBurst(e.clientX, e.clientY, 12);
    };
    const onMove = (e: MouseEvent) => {
      if (!hoveringRef.current) return;
      spawnBurst(e.clientX, e.clientY, 3);
    };
    const onLeave = () => {
      hoveringRef.current = false;
    };

    wrap.addEventListener("mouseenter", onEnter);
    wrap.addEventListener("mousemove", onMove);
    wrap.addEventListener("mouseleave", onLeave);

    return () => {
      ro.disconnect();
      wrap.removeEventListener("mouseenter", onEnter);
      wrap.removeEventListener("mousemove", onMove);
      wrap.removeEventListener("mouseleave", onLeave);
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, []);

  return (
    <div ref={wrapRef} className="shatter-wrap">
      <canvas ref={canvasRef} className="shatter-canvas" aria-hidden="true" />
      <button
        type="button"
        className={`btn btn-mono-primary hero-cta ${className}`}
        onClick={onClick}
        disabled={disabled}
      >
        {children}
      </button>
    </div>
  );
}

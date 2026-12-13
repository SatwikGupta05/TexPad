import { useEffect, useRef, useState } from "react";
import * as pdfjsLib from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { Loader2, ZoomIn, ZoomOut } from "lucide-react";

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl;

export interface PdfClickPayload {
  page: number;
  x: number;
  y: number;
  clickedWord: string;
  phrase: string;
}

interface PdfPreviewProps {
  url: string;
  onPageClick?: (payload: PdfClickPayload) => void;
}

interface TextBox {
  str: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

function extractHitText(
  boxes: TextBox[],
  pdfX: number,
  pdfYBottom: number
): { clickedWord: string; phrase: string } {
  if (boxes.length === 0) return { clickedWord: "", phrase: "" };

  let bestBox: TextBox | null = null;
  let bestDist = Infinity;

  for (const b of boxes) {
    const dx =
      pdfX >= b.x - 3 && pdfX <= b.x + b.w + 3
        ? 0
        : Math.min(Math.abs(pdfX - b.x), Math.abs(pdfX - (b.x + b.w)));
    const dy =
      pdfYBottom >= b.y - 4 && pdfYBottom <= b.y + b.h + 4
        ? 0
        : Math.min(Math.abs(pdfYBottom - b.y), Math.abs(pdfYBottom - (b.y + b.h)));
    const dist = dy * 4 + dx;
    if (dist < bestDist) {
      bestDist = dist;
      bestBox = b;
    }
  }

  if (!bestBox || bestDist > 40) {
    return { clickedWord: "", phrase: "" };
  }

  const raw = bestBox.str;
  let clickedWord = raw.trim();
  if (bestBox.w > 0 && raw.length > 0) {
    const ratio = Math.max(0, Math.min(0.999, (pdfX - bestBox.x) / bestBox.w));
    const charIdx = Math.floor(ratio * raw.length);
    // Expand left and right to word boundaries
    let left = charIdx;
    let right = charIdx;
    while (left > 0 && !/\s/.test(raw[left - 1])) left--;
    while (right < raw.length && !/\s/.test(raw[right])) right++;
    const word = raw.slice(left, right).replace(/^[,.;:!?()[\]{}"']+|[,.;:!?()[\]{}"']+$/g, "");
    if (word) clickedWord = word;
  }

  // Collect nearby words on roughly the same baseline as a phrase fallback
  const sameLine = boxes
    .filter((b) => Math.abs(b.y - bestBox!.y) <= 5)
    .sort((a, b) => a.x - b.x)
    .map((b) => b.str.trim())
    .filter(Boolean);
  const phrase = sameLine.join(" ").slice(0, 80);

  return { clickedWord, phrase };
}

export default function PdfPreview({ url, onPageClick }: PdfPreviewProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const onPageClickRef = useRef(onPageClick);
  onPageClickRef.current = onPageClick;

  const [zoom, setZoom] = useState<number>(1.15);
  const [numPages, setNumPages] = useState<number>(0);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [pdfBytes, setPdfBytes] = useState<Uint8Array | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setLoading(true);
    setError(null);

    fetch(url, { cache: "no-store", signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) {
          throw new Error(`Failed to load PDF (${res.status})`);
        }
        const buf = await res.arrayBuffer();
        if (!active) return;
        setPdfBytes(new Uint8Array(buf));
      })
      .catch((err: unknown) => {
        if (!active || controller.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Failed to load PDF.");
        setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [url]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || !pdfBytes) return;

    let cancelled = false;
    setLoading(true);
    setError(null);

    const dataCopy = pdfBytes.slice();
    const loadingTask = pdfjsLib.getDocument({ data: dataCopy });

    loadingTask.promise
      .then(async (pdfDoc) => {
        if (cancelled) {
          await pdfDoc.cleanup();
          return;
        }
        setNumPages(pdfDoc.numPages);
        container.innerHTML = "";
        const dpr = window.devicePixelRatio || 1;

        for (let pageNum = 1; pageNum <= pdfDoc.numPages; pageNum++) {
          if (cancelled) break;
          const page = await pdfDoc.getPage(pageNum);
          if (cancelled) break;

          const viewport = page.getViewport({ scale: zoom });
          const unscaledViewport = page.getViewport({ scale: 1 });
          const pageHeightPt = unscaledViewport.height;

          const wrapper = document.createElement("div");
          wrapper.className = "pdf-page-wrapper";

          const canvas = document.createElement("canvas");
          canvas.className = "pdf-page-canvas";
          canvas.width = Math.floor(viewport.width * dpr);
          canvas.height = Math.floor(viewport.height * dpr);
          canvas.style.width = `${Math.floor(viewport.width)}px`;
          canvas.style.height = `${Math.floor(viewport.height)}px`;

          wrapper.appendChild(canvas);
          container.appendChild(wrapper);

          const ctx = canvas.getContext("2d");
          if (ctx) {
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            await page.render({
              canvas,
              canvasContext: ctx,
              viewport
            }).promise;
          }

          // Extract text positions for click-to-source word resolution
          const textContent = await page.getTextContent();
          const boxes: TextBox[] = [];
          for (const item of textContent.items) {
            if ("str" in item && item.str.trim()) {
              boxes.push({
                str: item.str,
                x: item.transform[4],
                y: item.transform[5],
                w: Math.max(2, item.width || 0),
                h: Math.max(8, item.height || Math.abs(item.transform[3]) || 10)
              });
            }
          }

          const currentPageNum = pageNum;
          canvas.addEventListener("click", (ev: MouseEvent) => {
            if (!onPageClickRef.current) return;
            const rect = canvas.getBoundingClientRect();
            const clickX = ev.clientX - rect.left;
            const clickY = ev.clientY - rect.top;
            const [pdfX, pdfYBottom] = viewport.convertToPdfPoint(clickX, clickY);
            const pdfYTop = pageHeightPt - pdfYBottom;
            const { clickedWord, phrase } = extractHitText(
              boxes,
              pdfX,
              pdfYBottom
            );
            onPageClickRef.current({
              page: currentPageNum,
              x: pdfX,
              y: pdfYTop,
              clickedWord,
              phrase
            });
          });
        }
        if (!cancelled) {
          setLoading(false);
        }
        await pdfDoc.cleanup();
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Unable to render PDF.");
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
      void loadingTask.destroy();
    };
  }, [pdfBytes, zoom]);

  return (
    <div className="pdf-viewer-root">
      <div className="pdf-toolbar">
        <div className="pdf-toolbar-left">
          <span className="pdf-toolbar-title">Preview</span>
          <span className="pdf-toolbar-meta">
            {numPages > 0 ? `${numPages} page${numPages > 1 ? "s" : ""}` : "Loading"}
            {" · Click text to jump"}
          </span>
        </div>
        <div className="pdf-zoom-segmented" role="group" aria-label="PDF zoom">
          <button
            type="button"
            className="pdf-zoom-btn"
            onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.15).toFixed(2)))}
            title="Zoom out"
          >
            <ZoomOut size={13} />
          </button>
          <span className="pdf-zoom-label">{Math.round(zoom * 100)}%</span>
          <button
            type="button"
            className="pdf-zoom-btn"
            onClick={() => setZoom((z) => Math.min(2.5, +(z + 0.15).toFixed(2)))}
            title="Zoom in"
          >
            <ZoomIn size={13} />
          </button>
        </div>
      </div>

      {error ? (
        <div className="empty-state">
          <span style={{ color: "#e4e4e7" }}>{error}</span>
        </div>
      ) : (
        <div className="pdf-scroll-area">
          {loading && (
            <div className="pdf-loading-overlay">
              <Loader2 size={18} className="spin" />
              <span>Rendering PDF...</span>
            </div>
          )}
          <div ref={containerRef} className="pdf-pages-stack" />
        </div>
      )}
    </div>
  );
}

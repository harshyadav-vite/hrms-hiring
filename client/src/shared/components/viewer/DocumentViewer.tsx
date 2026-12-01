import {
  ChevronLeft,
  ChevronRight,
  Download,
  Maximize,
  Minimize,
  PanelLeft,
  Printer,
  ZoomIn,
  ZoomOut,
  MoveHorizontal,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { openPdf, type PdfDoc } from "./pdfEngine";
import type { ViewerSource } from "./sources";
import "./viewer.css";

export interface DocumentViewerProps {
  source: ViewerSource;
  title: string;
  /** Default true. The Download button also needs `download`; it is never shown without it. */
  allowDownload?: boolean;
  /** Default true. The Print button also needs `onPrint`; it is never shown without it. */
  allowPrint?: boolean;
  /** Print through the server print endpoint (logs `document.printed`). */
  onPrint?(): void;
  /**
   * Download through the server attachment endpoint (logs `document.downloaded`). The viewer never
   * saves or prints the bytes it fetched for viewing itself, so access stays decided and logged by the server.
   */
  download?: () => Promise<void>;
}

type Kind = "pdf" | "image" | "other";
interface Loaded {
  data: ArrayBuffer;
  contentType: string;
  filename: string;
  kind: Kind;
}

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];
const STAGE_PADDING = 32;

function kindOf(contentType: string, filename: string): Kind {
  const ct = contentType.toLowerCase();
  const name = filename.toLowerCase();
  if (ct === "application/pdf" || name.endsWith(".pdf")) return "pdf";
  if (ct === "image/jpeg" || ct === "image/png" || /\.(jpe?g|png)$/.test(name)) return "image";
  return "other";
}

/**
 * Inline viewer: PDFs through PDF.js (worker bundled locally, no CDN), JPG/PNG as images, anything
 * else (DOCX, XLSX) is download-only. Keyboard: Left/Right pages, + and - zoom, 0 fit width.
 */
export function DocumentViewer({
  source,
  title,
  allowDownload = true,
  allowPrint,
  onPrint,
  download,
}: DocumentViewerProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  const [attempt, setAttempt] = useState(0);
  const [phase, setPhase] = useState<"loading" | "error" | "ready">("loading");
  const [file, setFile] = useState<Loaded | null>(null);
  const [doc, setDoc] = useState<PdfDoc | null>(null);
  const [page, setPage] = useState(1);
  const [manualScale, setManualScale] = useState(1);
  const [fit, setFit] = useState(true);
  const [pageWidth, setPageWidth] = useState(0);
  const [stageWidth, setStageWidth] = useState(0);
  const [thumbs, setThumbs] = useState(false);
  const [full, setFull] = useState(false);
  const [imageUrl, setImageUrl] = useState("");

  // ---- load bytes, then open the PDF ----
  useEffect(() => {
    let alive = true;
    let opened: PdfDoc | null = null;
    setPhase("loading");
    setFile(null);
    setDoc(null);
    setPage(1);
    (async () => {
      try {
        const loaded = await source.load();
        if (!alive) return;
        const kind = kindOf(loaded.contentType, loaded.filename);
        setFile({ ...loaded, kind });
        if (kind === "pdf") {
          opened = await openPdf(loaded.data);
          if (!alive) {
            opened.destroy();
            return;
          }
          setDoc(opened);
        }
        setPhase("ready");
      } catch {
        if (alive) setPhase("error");
      }
    })();
    return () => {
      alive = false;
      opened?.destroy();
    };
  }, [source, attempt]);

  // Object URL for images.
  useEffect(() => {
    if (file?.kind !== "image") return;
    const url = URL.createObjectURL(new Blob([file.data], { type: file.contentType }));
    setImageUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  // Stage width (for "fit width").
  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const measure = () => setStageWidth(el.clientWidth);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [phase, thumbs]);

  // Page width at scale 1 for the current page.
  useEffect(() => {
    if (!doc) return;
    let alive = true;
    void doc.pageSize(page).then((s) => alive && setPageWidth(s.width));
    return () => {
      alive = false;
    };
  }, [doc, page]);

  const fitScale =
    pageWidth > 0 && stageWidth > 0 ? Math.max(0.25, (stageWidth - STAGE_PADDING) / pageWidth) : 1;
  const scale = file?.kind === "pdf" && fit ? fitScale : manualScale;

  // ---- draw the current page ----
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!doc || !canvas) return;
    const r = doc.render(page, canvas, scale);
    r.promise.catch(() => setPhase("error"));
    return () => r.cancel();
  }, [doc, page, scale]);

  const pages = doc?.numPages ?? 1;
  const go = useCallback(
    (n: number) => setPage((p) => Math.min(Math.max(1, n), doc?.numPages ?? 1) || p),
    [doc],
  );

  const zoomBy = useCallback(
    (dir: 1 | -1) => {
      const current = file?.kind === "pdf" && fit ? fitScale : manualScale;
      const next =
        dir > 0
          ? (ZOOMS.find((z) => z > current + 0.01) ?? ZOOMS[ZOOMS.length - 1])
          : ([...ZOOMS].reverse().find((z) => z < current - 0.01) ?? ZOOMS[0]);
      setManualScale(next ?? 1);
      setFit(false);
    },
    [file, fit, fitScale, manualScale],
  );

  // ---- keyboard ----
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const t = e.target as HTMLElement;
      if (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT") return;
      if (phase !== "ready") return;
      if (e.key === "ArrowRight" && file?.kind === "pdf") {
        e.preventDefault();
        go(page + 1);
      } else if (e.key === "ArrowLeft" && file?.kind === "pdf") {
        e.preventDefault();
        go(page - 1);
      } else if (e.key === "+" || e.key === "=") {
        e.preventDefault();
        zoomBy(1);
      } else if (e.key === "-") {
        e.preventDefault();
        zoomBy(-1);
      } else if (e.key === "0") {
        e.preventDefault();
        setFit(true);
      }
    };
    root.addEventListener("keydown", onKey);
    return () => root.removeEventListener("keydown", onKey);
  }, [phase, file, page, go, zoomBy]);

  // ---- full screen ----
  useEffect(() => {
    const onChange = () => setFull(document.fullscreenElement === rootRef.current);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);
  const toggleFull = () => {
    const el = rootRef.current;
    if (!el) return;
    if (document.fullscreenElement) void document.exitFullscreen();
    else void el.requestFullscreen?.();
  };

  const showDownload = allowDownload && Boolean(download);
  const showPrint =
    allowPrint !== false && Boolean(onPrint) && phase === "ready" && file?.kind !== "other";
  const isPdf = file?.kind === "pdf";
  const canPaginate = isPdf && pages > 1;
  const percent = Math.round(scale * 100);

  return (
    <div ref={rootRef} className="dv-root" role="group" aria-label={`Document viewer: ${title}`}>
      <div className="dv-toolbar" role="toolbar" aria-label="Document viewer controls">
        <span className="dv-title" title={title}>
          {title}
        </span>
        {isPdf && (
          <>
            <Btn
              label="Show page thumbnails"
              pressed={thumbs}
              onClick={() => setThumbs((v) => !v)}
              icon={<PanelLeft size={16} />}
            />
            <span className="dv-sep" aria-hidden="true" />
            <Btn
              label="Previous page"
              disabled={page <= 1}
              onClick={() => go(page - 1)}
              icon={<ChevronLeft size={16} />}
            />
            <output className="dv-readout" aria-live="polite" aria-label="Current page">
              {page} / {pages}
            </output>
            <Btn
              label="Next page"
              disabled={!canPaginate || page >= pages}
              onClick={() => go(page + 1)}
              icon={<ChevronRight size={16} />}
            />
          </>
        )}
        {phase === "ready" && file?.kind !== "other" && (
          <>
            <span className="dv-sep" aria-hidden="true" />
            <Btn label="Zoom out" onClick={() => zoomBy(-1)} icon={<ZoomOut size={16} />} />
            <output className="dv-readout" aria-label="Zoom level">
              {percent}%
            </output>
            <Btn label="Zoom in" onClick={() => zoomBy(1)} icon={<ZoomIn size={16} />} />
            {isPdf && (
              <Btn
                label="Fit width"
                pressed={fit}
                onClick={() => setFit(true)}
                icon={<MoveHorizontal size={16} />}
              />
            )}
          </>
        )}
        <div className="dv-spacer" />
        {showPrint && (
          <Btn
            label="Print"
            onClick={() => onPrint?.()}
            icon={<Printer size={16} />}
            text="Print"
          />
        )}
        {showDownload && (
          <Btn
            label="Download"
            onClick={() => void download?.()}
            icon={<Download size={16} />}
            text="Download"
          />
        )}
        <Btn
          label={full ? "Exit full screen" : "Full screen"}
          pressed={full}
          onClick={toggleFull}
          icon={full ? <Minimize size={16} /> : <Maximize size={16} />}
        />
      </div>

      <div className="dv-body">
        {phase === "loading" && (
          <div className="dv-state" role="status">
            Loading document…
          </div>
        )}
        {phase === "error" && (
          <div className="dv-state" role="alert">
            <strong>This document could not be opened.</strong>
            <span>It may have been removed, or you may not have access.</span>
            <button type="button" className="dv-btn" onClick={() => setAttempt((a) => a + 1)}>
              Try again
            </button>
          </div>
        )}
        {phase === "ready" && file?.kind === "other" && (
          <div className="dv-state">
            <strong>This file type cannot be previewed.</strong>
            <span>{file.filename} is download-only. Download it to open it on your computer.</span>
          </div>
        )}
        {phase === "ready" && isPdf && doc && (
          <>
            {thumbs && (
              <ol className="dv-thumbs" aria-label="Page thumbnails">
                {Array.from({ length: pages }, (_, i) => (
                  <li key={i}>
                    <Thumb doc={doc} pageNumber={i + 1} current={page === i + 1} onPick={go} />
                  </li>
                ))}
              </ol>
            )}
            <div
              ref={stageRef}
              className="dv-stage"
              // A scrollable region must take focus so a zoomed page can be panned by keyboard (WCAG 2.1.1, a11y guide 9).
              // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
              tabIndex={0}
              role="region"
              aria-label={`${title}, page ${page} of ${pages}`}
            >
              {/* eslint-disable-next-line jsx-a11y/no-interactive-element-to-noninteractive-role -- a drawn page is an image to assistive tech */}
              <canvas ref={canvasRef} role="img" aria-label={`Page ${page} of ${pages}`} />
            </div>
          </>
        )}
        {phase === "ready" && file?.kind === "image" && (
          // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          <div ref={stageRef} className="dv-stage" tabIndex={0} role="region" aria-label={title}>
            {imageUrl && <img src={imageUrl} alt={title} style={{ width: `${scale * 100}%` }} />}
          </div>
        )}
      </div>
    </div>
  );
}

function Btn({
  label,
  icon,
  text,
  onClick,
  disabled,
  pressed,
}: {
  label: string;
  icon: ReactNode;
  text?: string;
  onClick(): void;
  disabled?: boolean;
  pressed?: boolean;
}) {
  return (
    <button
      type="button"
      className="dv-btn"
      aria-label={label}
      disabled={disabled}
      aria-pressed={pressed}
      onClick={onClick}
    >
      <span aria-hidden="true" style={{ display: "inline-flex" }}>
        {icon}
      </span>
      {text && <span>{text}</span>}
    </button>
  );
}

function Thumb({
  doc,
  pageNumber,
  current,
  onPick,
}: {
  doc: PdfDoc;
  pageNumber: number;
  current: boolean;
  onPick(n: number): void;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(typeof IntersectionObserver === "undefined");
  const hostRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (visible || !hostRef.current) return;
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        setVisible(true);
        io.disconnect();
      }
    });
    io.observe(hostRef.current);
    return () => io.disconnect();
  }, [visible]);

  useEffect(() => {
    if (!visible || !ref.current) return;
    const r = doc.render(pageNumber, ref.current, 0.18);
    r.promise.catch(() => {});
    return () => r.cancel();
  }, [visible, doc, pageNumber]);

  return (
    <button
      ref={hostRef}
      type="button"
      className="dv-thumb"
      aria-label={`Go to page ${pageNumber}`}
      aria-current={current ? "page" : undefined}
      onClick={() => onPick(pageNumber)}
    >
      <canvas ref={ref} aria-hidden="true" width={90} height={120} />
      <span aria-hidden="true">{pageNumber}</span>
    </button>
  );
}

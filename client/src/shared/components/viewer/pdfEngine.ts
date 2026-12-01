// The only module that touches pdfjs-dist. It is loaded lazily (the library is large) and the worker is
// bundled by Vite from node_modules via `?url`, so nothing is fetched from a CDN and a strict CSP works.

export interface PdfPageSize {
  width: number;
  height: number;
}

export interface PdfRender {
  promise: Promise<void>;
  cancel(): void;
}

export interface PdfDoc {
  numPages: number;
  /** Page size in CSS pixels at scale 1. */
  pageSize(pageNumber: number): Promise<PdfPageSize>;
  /** Draw a page onto `canvas` at `scale` (CSS pixels per PDF point), sharp on high-DPI screens. */
  render(pageNumber: number, canvas: HTMLCanvasElement, scale: number): PdfRender;
  destroy(): void;
}

let pdfjsPromise: Promise<typeof import("pdfjs-dist")> | null = null;

function loadPdfjs() {
  pdfjsPromise ??= (async () => {
    const [lib, worker] = await Promise.all([
      import("pdfjs-dist"),
      import("pdfjs-dist/build/pdf.worker.min.mjs?url"),
    ]);
    lib.GlobalWorkerOptions.workerSrc = worker.default;
    return lib;
  })();
  return pdfjsPromise;
}

/** Opens PDF bytes. pdf.js takes ownership of the buffer it is given, so it gets a copy. */
export async function openPdf(data: ArrayBuffer): Promise<PdfDoc> {
  const pdfjs = await loadPdfjs();
  const loading = pdfjs.getDocument({ data: new Uint8Array(data.slice(0)) });
  const doc = await loading.promise;
  return {
    numPages: doc.numPages,
    async pageSize(n) {
      const v = (await doc.getPage(n)).getViewport({ scale: 1 });
      return { width: v.width, height: v.height };
    },
    render(n, canvas, scale) {
      let task: { promise: Promise<unknown>; cancel(): void } | null = null;
      let cancelled = false;
      const promise = (async () => {
        const page = await doc.getPage(n);
        if (cancelled) return;
        const dpr = window.devicePixelRatio || 1;
        const viewport = page.getViewport({ scale: scale * dpr });
        canvas.width = Math.floor(viewport.width);
        canvas.height = Math.floor(viewport.height);
        canvas.style.width = `${Math.floor(viewport.width / dpr)}px`;
        canvas.style.height = `${Math.floor(viewport.height / dpr)}px`;
        task = page.render({ canvas, viewport });
        await task.promise;
      })();
      return {
        promise: promise.catch((e: unknown) => {
          // A cancelled render rejects with RenderingCancelledException: that is not an error.
          if (!(e instanceof Error) || e.name !== "RenderingCancelledException") throw e;
        }),
        cancel() {
          cancelled = true;
          task?.cancel();
        },
      };
    },
    destroy() {
      void loading.destroy();
    },
  };
}

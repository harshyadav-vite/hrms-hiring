// Saving files the browser has received. No axios import here: callers pass the response shape.

/** Pulls the file name out of a Content-Disposition header (RFC 5987 `filename*` wins). */
export function filenameFromDisposition(header: unknown, fallback = "download"): string {
  if (typeof header !== "string" || !header) return fallback;
  const star = /filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)/i.exec(header);
  if (star?.[1]) {
    try {
      return sanitize(decodeURIComponent(star[1].trim()), fallback);
    } catch {
      /* fall through to the plain form */
    }
  }
  const quoted = /filename\s*=\s*"((?:[^"\\]|\\.)*)"/i.exec(header);
  if (quoted?.[1]) return sanitize(quoted[1].replace(/\\(.)/g, "$1"), fallback);
  const bare = /filename\s*=\s*([^;]+)/i.exec(header);
  if (bare?.[1]) return sanitize(bare[1].trim(), fallback);
  return fallback;
}

/** Strip any path part: the server decides the name, never a folder. */
function sanitize(name: string, fallback: string): string {
  const base = name.split(/[\\/]/).pop()?.trim() ?? "";
  return base || fallback;
}

/** Hands a Blob to the browser as a download. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
  // Give the browser a tick to start the download before releasing the object URL.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export interface BlobResponseLike {
  data: Blob;
  headers: Record<string, unknown>;
}

/** Saves an API file response under the name in its Content-Disposition (or `fallback`). */
export function saveResponse(res: BlobResponseLike, fallback: string): string {
  const name = filenameFromDisposition(res.headers["content-disposition"], fallback);
  saveBlob(res.data, name);
  return name;
}

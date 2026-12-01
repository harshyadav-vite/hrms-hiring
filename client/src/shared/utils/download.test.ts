import { filenameFromDisposition, saveBlob } from "./download";
import { buildSheetBlob, escapeCell, readSheet } from "./sheet";

describe("filenameFromDisposition", () => {
  it("prefers the RFC 5987 form", () => {
    expect(
      filenameFromDisposition(
        `attachment; filename="x.xlsx"; filename*=UTF-8''Applicants%20%E2%82%B9.xlsx`,
      ),
    ).toBe("Applicants ₹.xlsx");
  });
  it("reads quoted and bare names and strips folders", () => {
    expect(filenameFromDisposition('attachment; filename="Jobs_vdtc_30-11-2026_1430.xlsx"')).toBe(
      "Jobs_vdtc_30-11-2026_1430.xlsx",
    );
    expect(filenameFromDisposition("attachment; filename=a.csv")).toBe("a.csv");
    expect(filenameFromDisposition('attachment; filename="../../etc/passwd"')).toBe("passwd");
  });
  it("falls back when there is no header", () => {
    expect(filenameFromDisposition(undefined, "file.bin")).toBe("file.bin");
  });
});

describe("saveBlob", () => {
  it("clicks a temporary download link", () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    saveBlob(new Blob(["a"]), "a.txt");
    expect(click).toHaveBeenCalledOnce();
    expect(document.querySelector("a[download]")).toBeNull();
    click.mockRestore();
  });
});

describe("sheet", () => {
  it("escapes formula-looking text", () => {
    expect(escapeCell("=SUM(A1)")).toBe("'=SUM(A1)");
    expect(escapeCell("+91 98765")).toBe("'+91 98765");
    expect(escapeCell("Ravi")).toBe("Ravi");
    expect(escapeCell(12)).toBe(12);
  });
  it("round-trips a CSV through writeSheet and readSheet", async () => {
    const blob = buildSheetBlob(
      [{ a: "x", b: "=1" }],
      [
        { key: "a", header: "A" },
        { key: "b", header: "B" },
      ],
      "t.csv",
    );
    const file = new File([await blob.text()], "t.csv", { type: "text/csv" });
    const back = await readSheet(file);
    expect(back.headers).toEqual(["A", "B"]);
    expect(back.rows).toEqual([{ A: "x", B: "'=1" }]);
  });
  it("escapes formula-looking header cells too", async () => {
    const blob = buildSheetBlob([{ a: "x" }], [{ key: "a", header: "=HYPERLINK(1)" }], "t.csv");
    expect(await blob.text()).toContain("'=HYPERLINK(1)");
  });
  it("round-trips an xlsx", async () => {
    const blob = buildSheetBlob([{ n: "Ravi" }], [{ key: "n", header: "Name" }], "t.xlsx");
    const file = new File([await blob.arrayBuffer()], "t.xlsx");
    const back = await readSheet(file);
    expect(back.rows).toEqual([{ Name: "Ravi" }]);
  });
});

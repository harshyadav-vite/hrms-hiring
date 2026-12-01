import {
  formatDateText,
  formatRupees,
  formatTimeText,
  groupIndian,
  normalizeExperience,
  parseDateText,
  parseMoneyText,
  parsePhone,
  parseTimeText,
  splitE164,
} from "./parsers";

describe("dates", () => {
  it.each([
    ["30-11-2026", "2026-11-30"],
    ["30/11/2026", "2026-11-30"],
    ["30.11.2026", "2026-11-30"],
    ["3-1-2026", "2026-01-03"],
    [" 29-02-2028 ", "2028-02-29"],
  ])("parses %s", (text, iso) => {
    expect(parseDateText(text)).toEqual({ kind: "ok", value: iso });
  });
  it.each([
    "31-11-2026",
    "29-02-2027",
    "2026-11-30",
    "30-13-2026",
    "00-01-2026",
    "30-11-26",
    "abc",
  ])("rejects %s", (text) => expect(parseDateText(text)).toEqual({ kind: "invalid" }));
  it("treats blank as empty", () => expect(parseDateText("  ")).toEqual({ kind: "empty" }));
  it("formats ISO as DD-MM-YYYY", () => {
    expect(formatDateText("2026-11-30")).toBe("30-11-2026");
    expect(formatDateText("2026-11-30T09:00:00Z")).toBe("30-11-2026");
    expect(formatDateText("")).toBe("");
    expect(formatDateText(null)).toBe("");
  });
});

describe("time (12-hour in, 24-hour wire)", () => {
  it.each([
    ["2:30 pm", "14:30"],
    ["02:30PM", "14:30"],
    ["2.30 p.m.", "14:30"],
    ["230pm", "14:30"],
    ["12:00 am", "00:00"],
    ["12:15 PM", "12:15"],
    ["12 am", "00:00"],
    ["9", "09:00"],
    ["14:30", "14:30"],
    ["1430", "14:30"],
    ["9a", "09:00"],
  ])("parses %s", (text, hhmm) => expect(parseTimeText(text)).toEqual({ kind: "ok", value: hhmm }));
  it.each(["13 pm", "0 am", "25:00", "10:75", "noon", "2:3"])("rejects %s", (text) =>
    expect(parseTimeText(text)).toEqual({ kind: "invalid" }),
  );
  it("formats as hh:mm A", () => {
    expect(formatTimeText("14:30")).toBe("02:30 PM");
    expect(formatTimeText("00:05")).toBe("12:05 AM");
    expect(formatTimeText("12:00")).toBe("12:00 PM");
    expect(formatTimeText("09:00")).toBe("09:00 AM");
    expect(formatTimeText("")).toBe("");
  });
});

describe("money (integer rupees, Indian grouping)", () => {
  it.each([
    [0, "0"],
    [999, "999"],
    [1000, "1,000"],
    [100000, "1,00,000"],
    [600000, "6,00,000"],
    [1234567, "12,34,567"],
    [123456789, "12,34,56,789"],
  ])("groups %d", (n, text) => expect(groupIndian(n)).toBe(text));
  it("formats with the rupee sign", () => expect(formatRupees(600000)).toBe("₹ 6,00,000"));
  it.each([
    ["6,00,000", 600000],
    ["₹ 6,00,000", 600000],
    ["600000", 600000],
    [" 12 ", 12],
  ])("parses %s", (text, n) => expect(parseMoneyText(text)).toEqual({ kind: "ok", value: n }));
  it.each(["5.5", "abc", "-5", "99999999999999999999"])("rejects %s", (t) =>
    expect(parseMoneyText(t)).toEqual({ kind: "invalid" }),
  );
  it("blank is empty", () => expect(parseMoneyText("")).toEqual({ kind: "empty" }));
});

describe("phone (+91 default, E.164 out)", () => {
  it("builds E.164 from the code and a 10-digit Indian number", () => {
    expect(parsePhone("+91", "98765 43210")).toMatchObject({ kind: "ok", value: "+919876543210" });
    expect(parsePhone("+91", "098765 43210")).toMatchObject({ kind: "ok", value: "+919876543210" });
  });
  it("rejects short, long and wrongly started Indian numbers", () => {
    expect(parsePhone("+91", "98765")).toEqual({ kind: "invalid" });
    expect(parsePhone("+91", "5876543210")).toEqual({ kind: "invalid" });
    expect(parsePhone("+91", "98765432101")).toEqual({ kind: "invalid" });
  });
  it("accepts other countries by length", () => {
    expect(parsePhone("+44", "7911 123456")).toMatchObject({ value: "+447911123456" });
    expect(parsePhone("+971", "501234567")).toMatchObject({ value: "+971501234567" });
    expect(parsePhone("+44", "123")).toEqual({ kind: "invalid" });
  });
  it("a number typed with + overrides the code box", () => {
    expect(parsePhone("+91", "+44 7911 123456")).toMatchObject({
      kind: "ok",
      value: "+447911123456",
      code: "+44",
    });
    expect(parsePhone("+91", "+999 123")).toEqual({ kind: "invalid" });
  });
  it("blank is empty", () => expect(parsePhone("+91", " ")).toEqual({ kind: "empty" }));
  it("splits stored E.164 back into code and number", () => {
    expect(splitE164("+919876543210")).toEqual({ code: "+91", national: "9876543210" });
    expect(splitE164("+971501234567")).toEqual({ code: "+971", national: "501234567" });
    expect(splitE164("+14155550123")).toEqual({ code: "+1", national: "4155550123" });
    expect(splitE164("")).toEqual({ code: "+91", national: "" });
  });
});

describe("experience", () => {
  it("carries months into years", () => {
    expect(normalizeExperience(1, 14)).toEqual({ years: 2, months: 2 });
    expect(normalizeExperience(0, 12)).toEqual({ years: 1, months: 0 });
    expect(normalizeExperience(3, 5)).toEqual({ years: 3, months: 5 });
  });
  it("cleans bad numbers", () => {
    expect(normalizeExperience(-1, Number.NaN)).toEqual({ years: 0, months: 0 });
    expect(normalizeExperience(2.7, 3.9)).toEqual({ years: 2, months: 3 });
  });
});

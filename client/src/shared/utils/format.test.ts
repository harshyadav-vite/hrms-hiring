import {
  fileStamp,
  formatDate,
  formatDateLong,
  formatDateTime,
  formatExperience,
  formatINR,
  formatNumber,
  formatScore,
  formatTime,
  parseDateInput,
} from "./format";

describe("formatINR", () => {
  it("groups the Indian way", () => {
    expect(formatINR(600000)).toBe("₹ 6,00,000");
    expect(formatINR(12345678)).toBe("₹ 1,23,45,678");
    expect(formatINR(999)).toBe("₹ 999");
    expect(formatINR(1000)).toBe("₹ 1,000");
    expect(formatINR(100000)).toBe("₹ 1,00,000");
  });
  it("handles zero, negatives and paise", () => {
    expect(formatINR(0)).toBe("₹ 0");
    expect(formatINR(-250000)).toBe("-₹ 2,50,000");
    expect(formatINR(1250.5)).toBe("₹ 1,250.50");
  });
  it("shows a dash for missing values", () => {
    expect(formatINR(null)).toBe("—");
    expect(formatINR(undefined)).toBe("—");
    expect(formatINR(Number.NaN)).toBe("—");
  });
});

describe("formatNumber", () => {
  it("uses Indian grouping", () => {
    expect(formatNumber(1432)).toBe("1,432");
    expect(formatNumber(1234567)).toBe("12,34,567");
    expect(formatNumber(0)).toBe("0");
  });
});

describe("dates", () => {
  it("formats calendar dates without shifting them", () => {
    expect(formatDate("2026-11-30")).toBe("30-11-2026");
    expect(formatDateLong("2026-11-30")).toBe("30 Nov 2026");
  });
  it("rolls UTC instants over to the IST day", () => {
    expect(formatDate("2026-11-30T18:30:00Z")).toBe("01-12-2026");
    expect(formatDate("2026-11-30T18:29:59Z")).toBe("30-11-2026");
    expect(formatDateTime("2026-11-30T18:30:00Z")).toBe("01-12-2026 12:00 AM");
  });
  it("formats 12-hour times including the edges", () => {
    expect(formatTime("2026-11-30T09:00:00Z")).toBe("02:30 PM");
    expect(formatTime("2026-11-30T18:30:00Z")).toBe("12:00 AM");
    expect(formatTime("2026-11-30T06:30:00Z")).toBe("12:00 PM");
    expect(formatTime("2026-11-30T06:29:00Z")).toBe("11:59 AM");
    expect(formatTime("00:00")).toBe("12:00 AM");
    expect(formatTime("12:00:00")).toBe("12:00 PM");
    expect(formatTime("14:30")).toBe("02:30 PM");
    expect(formatTime("24:10")).toBe("—");
  });
  it("combines date and time", () => {
    expect(formatDateTime("2026-11-30T09:00:00Z")).toBe("30-11-2026 02:30 PM");
    expect(formatDateTime("2026-11-30")).toBe("30-11-2026");
  });
  it("returns a dash for empty or garbage input", () => {
    expect(formatDate(null)).toBe("—");
    expect(formatDate("")).toBe("—");
    expect(formatDate("not a date")).toBe("—");
    expect(formatTime(undefined)).toBe("—");
  });
});

describe("parseDateInput", () => {
  it("converts DD-MM-YYYY to ISO", () => {
    expect(parseDateInput("30-11-2026")).toBe("2026-11-30");
    expect(parseDateInput(" 01-02-2027 ")).toBe("2027-02-01");
  });
  it("rejects impossible or mis-shaped dates", () => {
    expect(parseDateInput("31-02-2026")).toBeNull();
    expect(parseDateInput("2026-11-30")).toBeNull();
    expect(parseDateInput("30/11/2026")).toBeNull();
    expect(parseDateInput("")).toBeNull();
    expect(parseDateInput("29-02-2026")).toBeNull();
    expect(parseDateInput("29-02-2028")).toBe("2028-02-29");
  });
});

describe("experience and score", () => {
  it("formats experience", () => {
    expect(formatExperience(3, 4)).toBe("3 yrs 4 mos");
    expect(formatExperience(1, 1)).toBe("1 yr 1 mo");
    expect(formatExperience(0, 6)).toBe("6 mos");
    expect(formatExperience(2, 0)).toBe("2 yrs");
    expect(formatExperience(0, 0)).toBe("0 yrs");
  });
  it("formats scores to one decimal", () => {
    expect(formatScore(7.5)).toBe("7.5");
    expect(formatScore(8)).toBe("8.0");
    expect(formatScore(null)).toBe("—");
  });
});

describe("fileStamp", () => {
  it("is the IST date and time for file names", () => {
    expect(fileStamp("2026-11-30T09:00:00Z")).toBe("30-11-2026_1430");
  });
});

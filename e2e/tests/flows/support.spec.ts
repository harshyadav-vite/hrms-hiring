// C1 checks for the support layer used by the VDTC and Vite flows (and by U34 guards).
// Pure helpers are checked without a browser; the stack and sign-in checks need the dev stack.
import { expect, test } from "../../support/test";
import { assertStackUp, checkStack } from "../../support/stack";
import { dmy, inrDigits, rupees, DATE_DMY, TIME_12H, DATETIME_12H } from "../../support/formatters";
import { otpFrom, parseEml, statusPathFrom } from "../../support/mail";
import { signInBootstrapAdmin } from "../../support/users";

test.describe("formatters (D01-D04)", () => {
  test("Indian digit grouping and rupee symbol", () => {
    expect(inrDigits(0)).toBe("0");
    expect(inrDigits(950)).toBe("950");
    expect(inrDigits(600000)).toBe("6,00,000");
    expect(inrDigits(12345678)).toBe("1,23,45,678");
    expect(rupees(600000)).toBe("₹ 6,00,000");
  });

  test("dates are DD-MM-YYYY and times are 12-hour", () => {
    expect(dmy(2026, 11, 30)).toBe("30-11-2026");
    expect(dmy(2026, 4, 1)).toBe("01-04-2026");
    expect("30-11-2026").toMatch(DATE_DMY);
    expect("02:30 PM").toMatch(TIME_12H);
    expect("14:30").not.toMatch(TIME_12H);
    expect("30-11-2026 02:30 PM").toMatch(DATETIME_12H);
    expect("2026-11-30T14:30:00Z").not.toMatch(DATE_DMY);
  });
});

test.describe("mail reader", () => {
  const multipart = [
    "From: noreply@example.com",
    "To: dev-mailbox@example.com",
    "X-HRMS-Original-To: candidate.one@example.com",
    "Subject: Your verification code for V. D. Tiwari & Co.",
    'Content-Type: multipart/alternative; boundary="b1"',
    "",
    "--b1",
    "Content-Type: text/plain; charset=utf-8",
    "Content-Transfer-Encoding: quoted-printable",
    "",
    "Your code is: 48290=",
    "1",
    "",
    "--b1",
    "Content-Type: text/html; charset=utf-8",
    "Content-Transfer-Encoding: quoted-printable",
    "",
    "<p>Status: https://hrms.example.com/status/AbC_123-x.y</p>",
    "--b1--",
    "",
  ].join("\r\n");

  test("reads subject, original recipient, OTP and status link", () => {
    const message = parseEml("sample.eml", multipart, 0);
    expect(message.subject).toContain("verification code");
    expect(message.originalTo).toBe("candidate.one@example.com");
    expect(message.to).toBe("dev-mailbox@example.com");
    expect(otpFrom(message)).toBe("482901");
    expect(statusPathFrom(message)).toBe("/status/AbC_123-x.y");
  });
});

test.describe("stack and sign-in (dev stack)", () => {
  test.beforeAll(async () => {
    await assertStackUp();
  });

  test("stack answers readyz and the client", async () => {
    const status = await checkStack();
    expect(status.apiUp, status.detail).toBe(true);
    expect(status.clientUp, status.detail).toBe(true);
  });

  test("bootstrap technical admin signs in and completes the forced change", async ({ page, request }) => {
    await signInBootstrapAdmin(page, request);
    await expect(page).not.toHaveURL(/login|change-password/);
  });
});

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { OtpStep, type OtpVerified } from "@/shared/public";
import { axeViolations } from "@/test/axe";
import { problem } from "@/test/handlers";
import { server } from "@/test/msw";
import { renderWithProviders } from "@/test/render";


const SENT = {
  sent: true,
  maskedEmail: "ra****@example.test",
  resendAfterSeconds: 60,
  expiresInMinutes: 10,
};
const REFUSAL = "We are unable to accept an application from this email address.";

interface Recorded {
  send: Record<string, unknown>[];
  verify: Record<string, unknown>[];
}

function serve(
  options: {
    send?: () => Response | Promise<Response>;
    verify?: () => Response | Promise<Response>;
  } = {},
) {
  const calls: Recorded = { send: [], verify: [] };
  server.use(
    http.post("*/api/v1/public/otp/send", async ({ request }) => {
      calls.send.push((await request.json()) as Record<string, unknown>);
      return options.send ? options.send() : HttpResponse.json(SENT);
    }),
    http.post("*/api/v1/public/otp/verify", async ({ request }) => {
      calls.verify.push((await request.json()) as Record<string, unknown>);
      return options.verify
        ? options.verify()
        : HttpResponse.json({
            verified: true,
            maskedEmail: SENT.maskedEmail,
            applyToken: "apply-1",
          });
    }),
  );
  return calls;
}

function renderStep(props: Partial<React.ComponentProps<typeof OtpStep>> = {}) {
  const onVerified = vi.fn<(r: OtpVerified) => void>();
  const view = renderWithProviders(
    <OtpStep
      purpose="apply"
      email="ravi.kumar@example.test"
      jobId="job-1"
      onVerified={onVerified}
      {...props}
    />,
  );
  return { ...view, onVerified };
}

describe("OtpStep", () => {
  it("sends a code when it opens and shows a one-time-code field with a resend timer", async () => {
    const calls = serve();
    renderStep();
    const field = await screen.findByLabelText(/6-digit code/);
    expect(calls.send).toEqual([
      { purpose: "apply", email: "ravi.kumar@example.test", jobId: "job-1" },
    ]);
    expect(field).toHaveAttribute("autocomplete", "one-time-code");
    expect(field).toHaveAttribute("inputmode", "numeric");
    expect(screen.getByText("ra****@example.test")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Resend in 1:00" })).toBeDisabled();
  });

  it("verifies the code (spaces allowed) and reports the apply token", async () => {
    const user = userEvent.setup();
    const calls = serve();
    const { onVerified } = renderStep();
    await user.type(await screen.findByLabelText(/6-digit code/), "123 456");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    await waitFor(() => expect(onVerified).toHaveBeenCalled());
    expect(calls.verify[0]).toEqual({
      purpose: "apply",
      email: "ravi.kumar@example.test",
      jobId: "job-1",
      code: "123456",
    });
    expect(onVerified).toHaveBeenCalledWith({
      applyToken: "apply-1",
      trusted: false,
      maskedEmail: "ra****@example.test",
    });
  });

  it("checks the shape of the code before calling the server", async () => {
    const user = userEvent.setup();
    const calls = serve();
    renderStep();
    await user.type(await screen.findByLabelText(/6-digit code/), "12ab");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByText("Enter the 6-digit code from your email")).toBeInTheDocument();
    expect(screen.getByLabelText(/6-digit code/)).toHaveAttribute("aria-invalid", "true");
    expect(calls.verify).toHaveLength(0);
  });

  it("shows a wrong code on the field and lets the candidate try again", async () => {
    const user = userEvent.setup();
    serve({ verify: () => problem(400, "OTP_INVALID", "That code is not correct.") });
    const { onVerified } = renderStep();
    await user.type(await screen.findByLabelText(/6-digit code/), "000000");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByText(/That code is not correct/)).toBeInTheDocument();
    expect(screen.getByLabelText(/6-digit code/)).toHaveAttribute("aria-invalid", "true");
    expect(onVerified).not.toHaveBeenCalled();
  });

  it.each([
    ["OTP_EXPIRED", 400, "That code has expired. Ask for a new one."],
    ["OTP_TOO_MANY_ATTEMPTS", 429, "Too many wrong codes. Ask for a new code and try again."],
  ])("explains %s with the server's words", async (code, status, detail) => {
    const user = userEvent.setup();
    serve({ verify: () => problem(status, code, detail) });
    renderStep();
    await user.type(await screen.findByLabelText(/6-digit code/), "123456");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
  });

  it("shows only the neutral refusal for a blocked address, and no code form", async () => {
    serve({ send: () => problem(403, "APPLICATION_REFUSED", REFUSAL) });
    renderStep();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(REFUSAL);
    expect(alert.textContent).toBe(REFUSAL);
    expect(screen.queryByLabelText(/6-digit code/)).toBeNull();
    expect(screen.queryByRole("button", { name: /resend|verify/i })).toBeNull();
  });

  it("shows the refusal too when the address is blocked between sending and verifying", async () => {
    const user = userEvent.setup();
    serve({ verify: () => problem(403, "APPLICATION_REFUSED", REFUSAL) });
    renderStep();
    await user.type(await screen.findByLabelText(/6-digit code/), "123456");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(REFUSAL);
    expect(screen.queryByLabelText(/6-digit code/)).toBeNull();
  });

  it("skips the code on a browser already trusted for the address", async () => {
    serve({ send: () => HttpResponse.json({ trusted: true, applyToken: "apply-trusted" }) });
    const { onVerified } = renderStep();
    await waitFor(() => expect(onVerified).toHaveBeenCalled());
    expect(onVerified).toHaveBeenCalledWith(
      expect.objectContaining({ trusted: true, applyToken: "apply-trusted" }),
    );
    expect(screen.queryByLabelText(/6-digit code/)).toBeNull();
  });

  it("asks for another code once the wait is over", async () => {
    const user = userEvent.setup();
    const calls = serve({ send: () => HttpResponse.json({ ...SENT, resendAfterSeconds: 0 }) });
    renderStep();
    const resend = await screen.findByRole("button", { name: "Resend code" });
    expect(resend).toBeEnabled();
    await user.click(resend);
    expect(await screen.findByText("A new code has been sent.")).toBeInTheDocument();
    expect(calls.send).toHaveLength(2);
  });

  it("takes the wait from the server when a code was asked for a moment ago", async () => {
    serve({
      send: () =>
        problem(
          429,
          "OTP_RESEND_TOO_SOON",
          "Please wait 45 seconds before asking for another code.",
        ),
    });
    renderStep();
    expect(await screen.findByRole("button", { name: /Resend in 0:4[45]/ })).toBeDisabled();
    expect(screen.getByLabelText(/6-digit code/)).toBeInTheDocument();
  });

  it("offers to try again when the code could not be sent", async () => {
    const user = userEvent.setup();
    let attempts = 0;
    const calls = serve({
      send: () =>
        ++attempts === 1
          ? problem(500, "INTERNAL_ERROR", "Something went wrong.")
          : HttpResponse.json(SENT),
    });
    renderStep();
    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong.");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByLabelText(/6-digit code/)).toBeInTheDocument();
    expect(calls.send).toHaveLength(2);
  });

  it("uses the status token and never asks for an email on the status purpose", async () => {
    const calls = serve({
      verify: () => HttpResponse.json({ verified: true, maskedEmail: SENT.maskedEmail }),
    });
    const user = userEvent.setup();
    const onVerified = vi.fn<(r: OtpVerified) => void>();
    renderWithProviders(
      <OtpStep
        purpose="status"
        token="status-token-123"
        maskedEmail="ra****@example.test"
        onVerified={onVerified}
      />,
    );
    await user.type(await screen.findByLabelText(/6-digit code/), "654321");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    await waitFor(() => expect(onVerified).toHaveBeenCalled());
    expect(calls.send[0]).toEqual({ purpose: "status", token: "status-token-123" });
    expect(calls.verify[0]).toEqual({
      purpose: "status",
      token: "status-token-123",
      code: "654321",
    });
    expect(onVerified).toHaveBeenCalledWith(expect.objectContaining({ applyToken: null }));
  });

  it("has no accessibility violations (code form and refusal)", async () => {
    serve();
    const form = renderStep();
    await screen.findByLabelText(/6-digit code/);
    expect(await axeViolations(form.container)).toEqual([]);
    form.unmount();

    serve({ send: () => problem(403, "APPLICATION_REFUSED", REFUSAL) });
    const refused = renderStep();
    await screen.findByRole("alert");
    expect(await axeViolations(refused.container)).toEqual([]);
  });
});

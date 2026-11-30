import { Button, Dialog, DialogActions, DialogContent, DialogTitle } from "@mui/material";
import { useEffect, useRef, useState } from "react";
import { endSession } from "@/api/hooks/auth";
import { useAuthStore } from "./authStore";
import { broadcastActivity } from "./crossTab";
import { getLastActivity, recordLocalActivity, touchActivity } from "./activity";
import { refreshMe } from "./bootstrap";

type Warning = { kind: "idle" | "absolute"; secondsLeft: number };

const ACTIVITY_EVENTS = ["pointerdown", "keydown", "wheel", "touchstart", "scroll"] as const;

function mmss(totalSeconds: number): string {
  const s = Math.max(0, totalSeconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function spoken(totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  const m = minutes > 0 ? `${minutes} ${minutes === 1 ? "minute" : "minutes"} ` : "";
  return `${m}${seconds} ${seconds === 1 ? "second" : "seconds"}`;
}

/**
 * Idle and absolute session limits, both taken from `/me.session` (never hard-coded):
 *  - idle: after `idleTimeoutSeconds` without activity in any tab the user is signed out; for the last
 *    `idleWarningSeconds` a countdown dialog offers "Stay signed in";
 *  - absolute: the cap is fixed at login and never slides; the user is warned and then signed out.
 * Activity in another tab arrives over BroadcastChannel and counts here too.
 */
export function SessionGuard() {
  const signedIn = useAuthStore((s) => s.status === "authenticated");
  const idleTimeoutSeconds = useAuthStore((s) => s.me?.session.idleTimeoutSeconds);
  const idleWarningSeconds = useAuthStore((s) => s.me?.session.idleWarningSeconds);
  const absoluteExpiresAt = useAuthStore((s) => s.me?.session.absoluteExpiresAt);
  const [warning, setWarning] = useState<Warning | null>(null);
  const warningRef = useRef<Warning | null>(null);
  /** The user pressed OK on the absolute-cap warning: do not show it again. */
  const absoluteDismissed = useRef(false);
  const primaryRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!signedIn || idleTimeoutSeconds === undefined || idleWarningSeconds === undefined) return;
    const absoluteAt = absoluteExpiresAt ? Date.parse(absoluteExpiresAt) : Number.POSITIVE_INFINITY;
    touchActivity(Date.now());

    const onActivity = () => {
      // While the countdown shows, only "Stay signed in" extends the session.
      if (!warningRef.current) recordLocalActivity();
    };
    for (const name of ACTIVITY_EVENTS)
      window.addEventListener(name, onActivity, { capture: true, passive: true });

    const show = (next: Warning | null) => {
      const prev = warningRef.current;
      if (prev?.kind === next?.kind && prev?.secondsLeft === next?.secondsLeft) return;
      warningRef.current = next;
      setWarning(next);
    };

    const tick = () => {
      const now = Date.now();
      const idleLeftMs = idleTimeoutSeconds * 1000 - (now - getLastActivity());
      const absoluteLeftMs = absoluteAt - now;
      if (absoluteLeftMs <= 0) {
        show(null);
        endSession("SESSION_EXPIRED");
        return;
      }
      if (idleLeftMs <= 0) {
        show(null);
        endSession("SESSION_IDLE");
        return;
      }
      const warnMs = idleWarningSeconds * 1000;
      const idleWarn = idleLeftMs <= warnMs;
      const absoluteWarn = absoluteLeftMs <= warnMs;
      if (!idleWarn && !absoluteWarn) {
        show(null);
      } else if (absoluteWarn && (!idleWarn || absoluteLeftMs <= idleLeftMs)) {
        show(
          absoluteDismissed.current
            ? null
            : { kind: "absolute", secondsLeft: Math.ceil(absoluteLeftMs / 1000) },
        );
      } else {
        show({ kind: "idle", secondsLeft: Math.ceil(idleLeftMs / 1000) });
      }
    };

    tick();
    const timer = setInterval(tick, 1000);
    return () => {
      clearInterval(timer);
      for (const name of ACTIVITY_EVENTS)
        window.removeEventListener(name, onActivity, { capture: true });
      warningRef.current = null;
      setWarning(null);
    };
  }, [signedIn, idleTimeoutSeconds, idleWarningSeconds, absoluteExpiresAt]);

  const stay = () => {
    const now = Date.now();
    touchActivity(now);
    broadcastActivity(now);
    warningRef.current = null;
    setWarning(null);
    // A real request, so the server's own idle clock is refreshed as well.
    void refreshMe();
  };

  if (!warning) return null;
  const idle = warning.kind === "idle";
  return (
    <Dialog
      open
      role="alertdialog"
      aria-labelledby="session-title"
      aria-describedby="session-body"
      slotProps={{ transition: { onEntered: () => primaryRef.current?.focus() } }}
    >
      <DialogTitle id="session-title">
        {idle ? "Are you still there?" : "Your session is ending"}
      </DialogTitle>
      <DialogContent id="session-body">
        {idle
          ? "You will be signed out soon because there has been no activity."
          : "For security, a session lasts a limited time. Save your work: you will be signed out soon and will need to sign in again."}
        <p style={{ margin: "12px 0 0", fontSize: "1.5rem", fontWeight: 600 }}>
          <span aria-hidden="true">{mmss(warning.secondsLeft)}</span>
          <span className="sr-only">Time left: {spoken(warning.secondsLeft)}</span>
        </p>
      </DialogContent>
      <DialogActions>
        <Button onClick={() => endSession("signed_out")} color="primary" variant="outlined">
          Sign out now
        </Button>
        {idle ? (
          <Button ref={primaryRef} onClick={stay} variant="contained">
            Stay signed in
          </Button>
        ) : (
          <Button
            ref={primaryRef}
            onClick={() => {
              absoluteDismissed.current = true;
              warningRef.current = null;
              setWarning(null);
            }}
            variant="contained"
          >
            OK
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}

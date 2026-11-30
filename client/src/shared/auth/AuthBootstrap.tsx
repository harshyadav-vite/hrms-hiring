import { useEffect, type ReactNode } from "react";
import { startCrossTabSync } from "./activity";
import { bootstrapSession } from "./bootstrap";
import { SessionGuard } from "./SessionGuard";

/**
 * Restores the session on load (refresh cookie, then /me), listens for logouts and activity in other
 * tabs, and runs the idle/absolute timers. Children render immediately: route guards decide what to
 * show while the status is "booting".
 */
export function AuthBootstrap({ children }: { children: ReactNode }) {
  useEffect(() => {
    void bootstrapSession();
    return startCrossTabSync();
  }, []);
  return (
    <>
      {children}
      <SessionGuard />
    </>
  );
}

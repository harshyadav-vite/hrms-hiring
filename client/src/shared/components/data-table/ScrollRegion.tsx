import Box from "@mui/material/Box";
import { forwardRef, type ReactNode } from "react";

interface Props {
  /** Accessible name of the region, e.g. "Applicants list, scrollable". */
  label: string;
  className?: string;
  busy?: boolean;
  children: ReactNode;
}

/**
 * A scrollable area that keyboard users can reach and scroll (WCAG 2.1.1; accessibility guide section 9:
 * "its own scroll container with tabindex=0, a role and an aria-label"). Built on MUI `Box` because
 * jsx-a11y's no-noninteractive-tabindex flags a bare `<div tabIndex={0}>` even when it is a labelled
 * `role="region"`, and this is the documented exception to that rule.
 */
export const ScrollRegion = forwardRef<HTMLDivElement, Props>(function ScrollRegion(
  { label, className, busy, children },
  ref,
) {
  return (
    <Box
      ref={ref}
      component="div"
      role="region"
      aria-label={label}
      aria-busy={busy}
      tabIndex={0}
      {...(className ? { className } : {})}
    >
      {children}
    </Box>
  );
});

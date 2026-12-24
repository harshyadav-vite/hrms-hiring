import { Button } from "@mui/material";
import { toastApiError } from "@/api/errors";
import { useSetAttendance, type Attendance, type BatchSlot } from "@/api/hooks/interviews";
import { Icon } from "@/shared/components/feedback";

/**
 * Two large Present / Absent buttons (M04: usable with a thumb at the desk). The pressed one shows
 * the current value; pressing it again sends nothing (the server would answer 409). Absent is a
 * no-show only: the candidate stays in Interview and the recruiter decides (H07). Attendance and the
 * written-test result are separate: after Present the marks (or "Did not take the test") follow.
 */
export function AttendanceControl({
  company,
  interviewId,
  candidateName,
  attendance,
  isOpen,
  state,
  canMark,
  size = "large",
}: {
  company: string;
  interviewId: string;
  candidateName: string;
  attendance: Attendance | null;
  isOpen: boolean;
  state: string;
  canMark: boolean;
  size?: "large" | "small";
}) {
  const mutation = useSetAttendance(company);
  const blocked = !isOpen
    ? "This application is closed."
    : state !== "scheduled"
      ? `This interview is ${state}.`
      : null;
  const disabled = !canMark || blocked !== null || mutation.isPending;
  const set = (next: Attendance) => {
    if (attendance === next) return;
    mutation.mutate(
      { id: interviewId, attendance: next },
      { onError: (e) => toastApiError(e, "The attendance could not be saved.") },
    );
  };
  const pressed = (value: Attendance) => attendance === value;
  const sx =
    size === "large" ? { minHeight: 48, minWidth: 112, fontSize: 16 } : { whiteSpace: "nowrap" };
  return (
    <div
      role="group"
      aria-label={`Attendance of ${candidateName}`}
      className="flex gap-2"
      title={blocked ?? undefined}
    >
      <Button
        variant={pressed("present") ? "contained" : "outlined"}
        color="success"
        size={size === "large" ? "medium" : "small"}
        aria-pressed={pressed("present")}
        disabled={disabled}
        onClick={() => set("present")}
        startIcon={<Icon name="Check" size={size === "large" ? 18 : 14} decorative />}
        sx={sx}
      >
        Present
      </Button>
      <Button
        variant={pressed("absent") ? "contained" : "outlined"}
        color="error"
        size={size === "large" ? "medium" : "small"}
        aria-pressed={pressed("absent")}
        disabled={disabled}
        onClick={() => set("absent")}
        startIcon={<Icon name="X" size={size === "large" ? 18 : 14} decorative />}
        sx={sx}
      >
        Absent
      </Button>
    </div>
  );
}

/** The day sheet's toggle for one slot. */
export function AttendanceToggle({
  company,
  slot,
  canMark,
}: {
  company: string;
  slot: BatchSlot;
  canMark: boolean;
}) {
  return (
    <AttendanceControl
      company={company}
      interviewId={slot.interviewId}
      candidateName={slot.candidateName}
      attendance={slot.attendance}
      isOpen={slot.isOpen}
      state={slot.state}
      canMark={canMark}
    />
  );
}

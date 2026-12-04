import { Button } from "@mui/material";
import { toastApiError } from "@/api/errors";
import { useSetAttendance, type Attendance, type BatchSlot } from "@/api/hooks/interviews";
import { Icon } from "@/shared/components/feedback";

/**
 * Two large Present / Absent buttons (M04: usable with a thumb at the desk). The pressed one shows
 * the current value; pressing it again sends nothing (the server would answer 409). Absent is a
 * no-show only: the candidate stays in Interview and the recruiter decides (H07).
 */
export function AttendanceToggle({
  company,
  slot,
  canMark,
}: {
  company: string;
  slot: BatchSlot;
  canMark: boolean;
}) {
  const mutation = useSetAttendance(company);
  const blocked = !slot.isOpen
    ? "This application is closed."
    : slot.state !== "scheduled"
      ? `This interview is ${slot.state}.`
      : null;
  const disabled = !canMark || blocked !== null || mutation.isPending;
  const set = (attendance: Attendance) => {
    if (slot.attendance === attendance) return;
    mutation.mutate(
      { id: slot.interviewId, attendance },
      { onError: (e) => toastApiError(e, "The attendance could not be saved.") },
    );
  };
  const pressed = (value: Attendance) => slot.attendance === value;
  return (
    <div
      role="group"
      aria-label={`Attendance of ${slot.candidateName}`}
      className="flex gap-2"
      title={blocked ?? undefined}
    >
      <Button
        variant={pressed("present") ? "contained" : "outlined"}
        color="success"
        aria-pressed={pressed("present")}
        disabled={disabled}
        onClick={() => set("present")}
        startIcon={<Icon name="Check" size={18} decorative />}
        sx={{ minHeight: 48, minWidth: 112, fontSize: 16 }}
      >
        Present
      </Button>
      <Button
        variant={pressed("absent") ? "contained" : "outlined"}
        color="error"
        aria-pressed={pressed("absent")}
        disabled={disabled}
        onClick={() => set("absent")}
        startIcon={<Icon name="X" size={18} decorative />}
        sx={{ minHeight: 48, minWidth: 112, fontSize: 16 }}
      >
        Absent
      </Button>
    </div>
  );
}

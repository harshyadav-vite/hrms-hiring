import { Button } from "@mui/material";
import { Navigate, useNavigate } from "react-router";
import { toast } from "sonner";
import { endSession } from "@/api/hooks/auth";
import { useAuthStore } from "@/shared/auth/authStore";
import { LoadingScreen } from "@/shared/components/feedback/Screens";
import { ChangePasswordForm } from "../components/ChangePasswordForm";

/** Forced on first login (C08): nothing else is reachable until a new password is set. */
export default function ChangePasswordPage() {
  const status = useAuthStore((s) => s.status);
  const forced = useAuthStore((s) => s.me?.user.mustChangePassword ?? false);
  const navigate = useNavigate();
  if (status === "booting") return <LoadingScreen label="Checking your session…" />;
  if (status === "anonymous") return <Navigate to="/login" replace />;

  return (
    <>
      <h1 className="m-0 mb-1 text-xl font-semibold text-ink-1">
        {forced ? "Set a new password" : "Change password"}
      </h1>
      <p className="m-0 mb-4 text-ink-3">
        {forced
          ? "For your security, choose a new password before you continue."
          : "Enter your current password and a new one."}
      </p>
      <ChangePasswordForm
        onChanged={() => {
          toast.success("Password changed");
          navigate("/", { replace: true });
        }}
      />
      {forced ? (
        <div className="mt-3 text-center">
          <Button size="small" onClick={() => endSession("signed_out")}>
            Sign out instead
          </Button>
        </div>
      ) : null}
    </>
  );
}

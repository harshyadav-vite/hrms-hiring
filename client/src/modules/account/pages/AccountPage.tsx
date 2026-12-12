import { Alert, Button, FormControlLabel, Switch } from "@mui/material";
import { toast } from "sonner";
import { toastApiError } from "@/api/errors";
import {
  useNotificationPreferences,
  useSaveNotificationPreferences,
  type NotificationPreference,
} from "@/api/hooks/notifications";
import { ChangePasswordForm } from "@/modules/auth/components/ChangePasswordForm";
import { useMe } from "@/shared/auth/permissions";
import { PageHeader } from "@/shared/components/PageHeader/PageHeader";
import { RoleChips } from "@/shared/layout/RoleChips";

function NotificationPreferences() {
  const prefs = useNotificationPreferences();
  const save = useSaveNotificationPreferences();

  const toggle = (type: string, email: boolean) => {
    const current = prefs.data ?? [];
    const next: NotificationPreference[] = current.map((p) =>
      p.type === type ? { ...p, email } : p,
    );
    save.mutate(next, {
      onSuccess: () => toast.success("Preference saved"),
      onError: (e) => toastApiError(e, "Could not save the preference"),
    });
  };

  return (
    <section aria-labelledby="prefs-title" className="rounded-lg border border-line bg-surface p-4">
      <h2 id="prefs-title" className="m-0 mb-1 text-base font-semibold">
        Notification emails
      </h2>
      <p className="m-0 mb-3 text-ink-3">
        You always see these in the bell. Choose which ones also arrive by email, straight away.
      </p>
      {prefs.isError ? (
        <Alert
          severity="error"
          role="alert"
          action={
            <Button color="inherit" size="small" onClick={() => void prefs.refetch()}>
              Try again
            </Button>
          }
        >
          Could not load your preferences.
        </Alert>
      ) : prefs.isLoading ? (
        <p role="status" className="m-0 text-ink-3">
          Loading preferences…
        </p>
      ) : (
        <fieldset className="m-0 flex flex-col gap-1 border-0 p-0" aria-busy={save.isPending}>
          <legend className="sr-only">Send me an email when</legend>
          {(prefs.data ?? []).map((p) => (
            <FormControlLabel
              key={p.type}
              label={p.label}
              control={
                <Switch checked={p.email} onChange={(_, checked) => toggle(p.type, checked)} />
              }
            />
          ))}
        </fieldset>
      )}
    </section>
  );
}

export default function AccountPage() {
  const { user } = useMe();
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-4">
      <PageHeader
        title="My account"
        subtitle={`${user.fullName} · ${user.email} · Employee ID ${user.employeeId}`}
      />
      <RoleChips className="-mt-2" />
      {/* Side by side on wide screens so neither section needs a scroll; stacked on narrow ones. */}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <section
          aria-labelledby="pw-title"
          className="rounded-lg border border-line bg-surface p-4"
        >
          <h2 id="pw-title" className="m-0 mb-3 text-base font-semibold">
            Change password
          </h2>
          <ChangePasswordForm onChanged={() => toast.success("Password changed")} />
        </section>
        <NotificationPreferences />
      </div>
    </div>
  );
}

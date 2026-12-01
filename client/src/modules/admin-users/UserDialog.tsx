import { zodResolver } from "@hookform/resolvers/zod";
import {
  Alert,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
} from "@mui/material";
import { useId, useMemo, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { applyFieldErrors, normalizeError, toastApiError } from "@/api/errors";
import {
  useCreateUser,
  useSaveUserCompanies,
  useUpdateUser,
  type UserRow,
} from "@/api/hooks/users";
import { useMe } from "@/shared/auth/permissions";
import {
  focusFirstInvalid,
  PasswordField,
  PasswordRules,
  passwordRules,
  TextField,
} from "@/shared/components/fields";
import { onCtrlEnter } from "@/shared/layout/shortcuts";
import { accessFromUser, accessProblems, sameAccess, toPutBody, type Access } from "./accessModel";
import { CompanyAccessEditor } from "./CompanyAccessEditor";
import { createUserSchema, editUserSchema, type CreateUserValues } from "./schemas";

interface Props {
  /** `null` = create a new user. */
  user: UserRow | null;
  open: boolean;
  onClose(): void;
}

const POLICY = "At least 12 characters, not a common password, and not like the email or name.";

/**
 * Create or edit a user: identity, the technical-admin switch, an initial password (new users only;
 * they must change it at first sign-in, AS-11) and the company access editor. Ctrl+Enter saves.
 */
export function UserDialog({ user, open, onClose }: Props) {
  // Remount per user so a stale form never shows another person's values.
  return open ? <UserForm key={user?.id ?? "new"} user={user} onClose={onClose} /> : null;
}

function UserForm({ user, onClose }: { user: UserRow | null; onClose(): void }) {
  const editing = user !== null;
  const titleId = useId();
  const me = useMe();
  const create = useCreateUser();
  const update = useUpdateUser();
  const saveAccess = useSaveUserCompanies();
  const initialAccess = useMemo<Access>(() => (user ? accessFromUser(user) : []), [user]);
  const [access, setAccess] = useState<Access>(initialAccess);
  const [accessErrors, setAccessErrors] = useState<string[]>([]);
  const [formError, setFormError] = useState<string | null>(null);

  const form = useForm<CreateUserValues>({
    resolver: zodResolver(editing ? editUserSchema : createUserSchema),
    defaultValues: {
      fullName: user?.fullName ?? "",
      email: user?.email ?? "",
      employeeId: user?.employeeId ?? "",
      isTechnicalAdmin: user?.isTechnicalAdmin ?? false,
      initialPassword: "",
    },
  });
  const initialPassword = useWatch({ control: form.control, name: "initialPassword" });
  const companies = me.companies.map((c) => ({ slug: c.slug, code: c.code, name: c.name }));
  const codeOf = (slug: string) => companies.find((c) => c.slug === slug)?.code ?? slug;
  const saving = create.isPending || update.isPending || saveAccess.isPending;

  const showServerError = (e: unknown) => {
    const error = normalizeError(e);
    const accessMessages = Object.entries(error.fieldErrors)
      .filter(([key]) => key.startsWith("companies"))
      .flatMap(([, messages]) => messages);
    if (accessMessages.length > 0) setAccessErrors(accessMessages);
    const handled = applyFieldErrors(e, form.setError);
    if (!handled) setFormError(error.detail || error.title);
    else if (error.detail === "" && accessMessages.length === 0) toastApiError(e);
  };

  const save = form.handleSubmit(
    async (values) => {
      setFormError(null);
      const problems = accessProblems(access, codeOf);
      setAccessErrors(problems);
      if (problems.length > 0) return;
      try {
        if (!user) {
          await create.mutateAsync({
            fullName: values.fullName.trim(),
            email: values.email.trim(),
            employeeId: values.employeeId.trim(),
            initialPassword: values.initialPassword,
            isTechnicalAdmin: values.isTechnicalAdmin,
            ...(access.length > 0 ? { companies: toPutBody(access).companies } : {}),
          });
          toast.success("User created. They must change the password at first sign-in.");
        } else {
          const identityChanged =
            values.fullName.trim() !== user.fullName ||
            values.email.trim().toLowerCase() !== user.email ||
            values.employeeId.trim() !== user.employeeId ||
            values.isTechnicalAdmin !== user.isTechnicalAdmin;
          if (identityChanged) {
            await update.mutateAsync({
              id: user.id,
              fullName: values.fullName.trim(),
              email: values.email.trim(),
              employeeId: values.employeeId.trim(),
              isTechnicalAdmin: values.isTechnicalAdmin,
              expectedUpdatedAt: user.updatedAt,
            });
          }
          if (!sameAccess(access, initialAccess)) {
            await saveAccess.mutateAsync({ id: user.id, companies: toPutBody(access).companies });
          }
          toast.success("User saved");
        }
        onClose();
      } catch (e) {
        showServerError(e);
      }
    },
    () => focusFirstInvalid(),
  );

  return (
    <Dialog
      open
      onClose={saving ? undefined : onClose}
      maxWidth="md"
      fullWidth
      aria-labelledby={titleId}
      onKeyDown={onCtrlEnter(() => void save())}
    >
      <DialogTitle id={titleId}>{editing ? `Edit ${user.fullName}` : "New user"}</DialogTitle>
      <DialogContent>
        <form
          id="user-form"
          onSubmit={(e) => void save(e)}
          noValidate
          className="flex flex-col gap-3 pt-1"
        >
          {formError ? (
            <Alert severity="error" role="alert">
              {formError}
            </Alert>
          ) : null}
          <div className="grid gap-3 sm:grid-cols-2">
            <TextField<CreateUserValues>
              control={form.control}
              name="fullName"
              label="Full name"
              required
              autoComplete="off"
            />
            <TextField<CreateUserValues>
              control={form.control}
              name="email"
              label="Email"
              type="email"
              required
              autoComplete="off"
            />
            <TextField<CreateUserValues>
              control={form.control}
              name="employeeId"
              label="Employee ID"
              required
              autoComplete="off"
              hint="Typed by hand; it must be unique."
            />
            <Controller
              control={form.control}
              name="isTechnicalAdmin"
              render={({ field }) => (
                <FormControlLabel
                  className="self-end"
                  label="Technical administrator (full access to every company)"
                  control={
                    <Checkbox checked={field.value} onChange={(_, v) => field.onChange(v)} />
                  }
                />
              )}
            />
          </div>
          {editing ? null : (
            <div className="flex flex-col gap-2">
              <PasswordField<CreateUserValues>
                control={form.control}
                name="initialPassword"
                label="Initial password"
                required
                autoComplete="new-password"
                hint={POLICY}
              />
              <PasswordRules rules={passwordRules({ value: initialPassword })} />
              <p className="m-0 text-xs text-ink-3">
                Tell the person this password in person or by phone. They must change it when they
                first sign in. It is not shown again.
              </p>
            </div>
          )}
          <CompanyAccessEditor
            companies={companies}
            value={access}
            onChange={(next) => {
              setAccess(next);
              setAccessErrors([]);
            }}
            errors={accessErrors}
          />
        </form>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" form="user-form" variant="contained" disabled={saving}>
          {saving ? "Saving…" : editing ? "Save changes" : "Create user"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

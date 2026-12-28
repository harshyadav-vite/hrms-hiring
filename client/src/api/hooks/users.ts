import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, cpath } from "@/api/client";
import { useIdempotentMutation } from "@/api/errors";

// Users admin API (brief C4). Global scope: /users, no company in the path. Lists follow AS-43; a
// global list's key has `null` in the company slot, so `[ "users", null ]` refreshes every grid.

export interface UserDepartment {
  id: string;
  name: string;
  code: string;
}

export interface UserCompany {
  slug: string;
  code: string;
  name: string;
  roles: string[];
  departmentIds: string[];
  departments: UserDepartment[];
  isDefault: boolean;
}

export interface UserRow {
  id: string;
  fullName: string;
  email: string;
  employeeId: string;
  status: "active" | "inactive";
  isTechnicalAdmin: boolean;
  mustChangePassword: boolean;
  lastLoginAt: string | null;
  createdAt: string;
  updatedAt: string;
  deactivatedAt: string | null;
  deactivationReason: string;
  companies: UserCompany[];
  defaultCompany: string | null;
}

/** One row of the "Company access" editor, in the shape `PUT /users/<id>/companies` takes. */
export interface CompanyAccessInput {
  slug: string;
  roles: string[];
  departmentIds: string[];
  isDefault: boolean;
}

/** The assignable roles (E09: fixed bundles in code). Labels are for display only. */
export const ROLE_OPTIONS = [
  { value: "hr_admin", label: "HR admin" },
  { value: "recruiter", label: "Recruiter" },
  { value: "hiring_manager", label: "Hiring manager" },
  { value: "panel_member", label: "Panel member" },
] as const;

export function roleLabel(role: string): string {
  const known = ROLE_OPTIONS.find((o) => o.value === role)?.label;
  if (known) return known;
  const text = role.replace(/_/g, " ").trim().toLowerCase();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "";
}

export const usersKeys = {
  all: ["users", null] as const,
};

export interface CreateUserInput {
  fullName: string;
  email: string;
  employeeId: string;
  initialPassword: string;
  isTechnicalAdmin?: boolean;
  companies?: CompanyAccessInput[];
}

export interface UpdateUserInput {
  id: string;
  fullName: string;
  email: string;
  employeeId: string;
  isTechnicalAdmin: boolean;
  expectedUpdatedAt: string;
}

function useRefreshUsers() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: usersKeys.all });
}

export function useCreateUser() {
  const refresh = useRefreshUsers();
  return useIdempotentMutation<CreateUserInput, UserRow>({
    gcTime: 0,
    mutationFn: async (input, ctx) =>
      (await api.post<UserRow>("/users", input, { idempotencyKey: ctx.idempotencyKey })).data,
    onSuccess: () => refresh(),
  });
}

export function useUpdateUser() {
  const refresh = useRefreshUsers();
  return useIdempotentMutation<UpdateUserInput, UserRow>({
    mutationFn: async ({ id, ...body }, ctx) =>
      (
        await api.patch<UserRow>(`/users/${encodeURIComponent(id)}`, body, {
          idempotencyKey: ctx.idempotencyKey,
        })
      ).data,
    onSuccess: () => refresh(),
  });
}

export function useSaveUserCompanies() {
  const refresh = useRefreshUsers();
  return useIdempotentMutation<{ id: string; companies: CompanyAccessInput[] }, UserRow>({
    mutationFn: async ({ id, companies }, ctx) =>
      (
        await api.put<UserRow>(
          `/users/${encodeURIComponent(id)}/companies`,
          { companies },
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: () => refresh(),
  });
}

export function useDeactivateUser() {
  const refresh = useRefreshUsers();
  return useIdempotentMutation<{ id: string; reason: string; expectedUpdatedAt?: string }, UserRow>(
    {
      mutationFn: async ({ id, ...body }, ctx) =>
        (
          await api.post<UserRow>(`/users/${encodeURIComponent(id)}/deactivate`, body, {
            idempotencyKey: ctx.idempotencyKey,
          })
        ).data,
      onSuccess: () => refresh(),
    },
  );
}

export function useReactivateUser() {
  const refresh = useRefreshUsers();
  return useIdempotentMutation<{ id: string }, UserRow>({
    mutationFn: async ({ id }, ctx) =>
      (
        await api.post<UserRow>(
          `/users/${encodeURIComponent(id)}/reactivate`,
          {},
          { idempotencyKey: ctx.idempotencyKey },
        )
      ).data,
    onSuccess: () => refresh(),
  });
}

/** The temporary password is sent once and never kept: `gcTime: 0` drops the variables at once. */
export function useResetUserPassword() {
  const refresh = useRefreshUsers();
  return useIdempotentMutation<{ id: string; temporaryPassword: string }, void>({
    gcTime: 0,
    mutationFn: async ({ id, temporaryPassword }, ctx) => {
      await api.post(
        `/users/${encodeURIComponent(id)}/reset-password`,
        { temporaryPassword },
        { idempotencyKey: ctx.idempotencyKey },
      );
    },
    onSuccess: () => refresh(),
  });
}

export interface DepartmentOption {
  id: string;
  name: string;
  code: string;
}

/**
 * Departments of one company for the access editor (U09's masters endpoint). If that endpoint is not
 * there yet, or fails, the editor shows "No departments" instead of breaking: `data` is an empty list.
 */
export function useCompanyDepartments(company: string | null, enabled: boolean) {
  return useQuery<DepartmentOption[]>({
    queryKey: ["masters", company, "relation", "/masters/departments", "access-editor"],
    enabled: enabled && Boolean(company),
    staleTime: 60_000,
    retry: 0,
    queryFn: async ({ signal }) => {
      try {
        const res = await api.get<{ results?: DepartmentOption[] }>(
          cpath(company ?? "", "/masters/departments"),
          { params: { pageSize: "250" }, signal },
        );
        return (res.data.results ?? []).map((d) => ({ id: d.id, name: d.name, code: d.code }));
      } catch {
        return [];
      }
    },
  });
}

import { useMemo, type ReactNode } from "react";
import { useParams } from "react-router";
import type { Me, MeCompany } from "@/api/hooks/me";
import { useUiStore } from "@/shared/store/ui";
import { useAuthStore } from "./authStore";

/** The signed-in profile. Throws when anonymous: use it only inside the protected tree. */
export function useMe(): Me {
  const me = useAuthStore((s) => s.me);
  if (!me) throw new Error("useMe() was called while signed out");
  return me;
}

/** Same, but null when signed out (for code that runs on public pages too). */
export function useMaybeMe(): Me | null {
  return useAuthStore((s) => s.me);
}

/**
 * The company this screen is working in: the `:company` route param when there is one, otherwise the
 * last company opened, otherwise the user's default. Null if none of those is assigned to the user.
 * Never switches silently: an unassigned slug in the URL yields null here and a 403 page in CompanyGate.
 */
export function useCurrentCompany(): MeCompany | null {
  const me = useAuthStore((s) => s.me);
  const params = useParams();
  const last = useUiStore((s) => s.lastCompany);
  if (!me) return null;
  const slug = params.company ?? last ?? me.defaultCompany;
  if (!slug) return null;
  return me.companies.find((c) => c.slug === slug) ?? null;
}

/** The company of the current `/c/:company/...` route (CONTRACTS 9.3). Valid inside CompanyGate. */
export function useCompany(): { slug: string; company: MeCompany } {
  const me = useMe();
  const { company: slug } = useParams();
  const company = me.companies.find((c) => c.slug === slug);
  if (!slug || !company) {
    throw new Error(
      `useCompany() used outside a company route or for an unassigned company (${slug ?? "none"})`,
    );
  }
  return { slug, company };
}

function toList(required: string | readonly string[]): readonly string[] {
  return typeof required === "string" ? [required] : required;
}

/** Pure check used by hooks, nav filtering and the command palette. Empty/undefined requirement = allowed. */
export function holdsPermission(
  held: ReadonlySet<string>,
  required: string | readonly string[] | undefined,
  mode: "any" | "all" = "any",
): boolean {
  if (required === undefined) return true;
  const keys = toList(required);
  if (keys.length === 0) return true;
  return mode === "all" ? keys.every((k) => held.has(k)) : keys.some((k) => held.has(k));
}

/** Permission keys the user holds in the current company, as a Set. */
export function useCompanyPermissionSet(): ReadonlySet<string> {
  const company = useCurrentCompany();
  return useMemo(() => new Set(company?.permissions ?? []), [company]);
}

/** Does the user hold this key in the current company? Gate UI on keys, never on role names. */
export function usePermission(key: string): boolean {
  return holdsPermission(useCompanyPermissionSet(), key);
}

export function usePermissions(keys: string[], mode: "any" | "all" = "any"): boolean {
  return holdsPermission(useCompanyPermissionSet(), keys, mode);
}

/** Global (technical-admin) keys: in this release only the technical admin holds them, all of them. */
export function useGlobalPermission(key: string): boolean {
  const isTechnicalAdmin = useAuthStore((s) => s.me?.user.isTechnicalAdmin ?? false);
  return key.length > 0 && isTechnicalAdmin;
}

export function useHasGlobalAccess(required: string | readonly string[] | undefined): boolean {
  const isTechnicalAdmin = useAuthStore((s) => s.me?.user.isTechnicalAdmin ?? false);
  return required === undefined || toList(required).length === 0 || isTechnicalAdmin;
}

/**
 * Render children only when the user holds the permission (any-of when an array). The UI is never
 * the security boundary: the server checks the same keys on every request.
 */
export function RequirePermission(props: {
  permission: string | string[];
  children: ReactNode;
  fallback?: ReactNode;
}): ReactNode {
  const allowed = holdsPermission(useCompanyPermissionSet(), props.permission);
  return allowed ? props.children : (props.fallback ?? null);
}

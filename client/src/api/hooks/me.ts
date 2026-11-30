import { api } from "@/api/client";
import type { Branding } from "@/theme/branding";

export type { Branding };

/** `GET /api/v1/me` (CONTRACTS 8.1). */
export interface MeUser {
  id: string;
  email: string;
  fullName: string;
  employeeId: string;
  isTechnicalAdmin: boolean;
  mustChangePassword: boolean;
}

export interface MeCompany {
  slug: string;
  code: string;
  name: string;
  /** Display only. Never branch on a role name: gate on `permissions` (usePermission). */
  roles: string[];
  permissions: string[];
  departmentIds: string[];
  setupComplete: boolean;
  branding: Branding;
}

export interface MeSession {
  accessExpiresAt: string;
  absoluteExpiresAt: string;
  idleTimeoutSeconds: number;
  idleWarningSeconds: number;
}

export interface Me {
  user: MeUser;
  companies: MeCompany[];
  defaultCompany: string | null;
  session: MeSession;
  pollSeconds: number;
  environment: string;
  version: string;
}

export const meKeys = { all: ["me"] as const };

export async function fetchMe(signal?: AbortSignal): Promise<Me> {
  const res = await api.get<Me>("/me", signal ? { signal } : undefined);
  return res.data;
}

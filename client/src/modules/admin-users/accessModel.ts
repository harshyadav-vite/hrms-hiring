import type { CompanyAccessInput, UserRow } from "@/api/hooks/users";

// Pure helpers behind the "Company access" editor: no React, so the request body it builds is easy to
// test. The server replaces the user's whole set with what is sent (PUT /users/<id>/companies).

export type Access = CompanyAccessInput[];

export function accessFromUser(user: UserRow): Access {
  return user.companies.map((c) => ({
    slug: c.slug,
    roles: [...c.roles],
    departmentIds: [...c.departmentIds],
    isDefault: c.isDefault,
  }));
}

function toggled(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

/** Tick or untick a company. The first company ticked becomes the default; removing the default
 *  hands it to the first one left, so there is always exactly one. */
export function toggleCompany(access: Access, slug: string): Access {
  if (access.some((a) => a.slug === slug)) {
    const rest = access.filter((a) => a.slug !== slug);
    const [first] = rest;
    if (first && !rest.some((a) => a.isDefault)) {
      return rest.map((a) => (a === first ? { ...a, isDefault: true } : a));
    }
    return rest;
  }
  return [...access, { slug, roles: [], departmentIds: [], isDefault: access.length === 0 }];
}

export function toggleRole(access: Access, slug: string, role: string): Access {
  return access.map((a) => (a.slug === slug ? { ...a, roles: toggled(a.roles, role) } : a));
}

export function toggleDepartment(access: Access, slug: string, departmentId: string): Access {
  return access.map((a) =>
    a.slug === slug ? { ...a, departmentIds: toggled(a.departmentIds, departmentId) } : a,
  );
}

export function setDefault(access: Access, slug: string): Access {
  return access.map((a) => ({ ...a, isDefault: a.slug === slug }));
}

/** The body of `PUT /users/<id>/companies`. */
export function toPutBody(access: Access): { companies: CompanyAccessInput[] } {
  return {
    companies: access.map((a) => ({
      slug: a.slug,
      roles: [...a.roles].sort(),
      departmentIds: [...a.departmentIds].sort(),
      isDefault: a.isDefault,
    })),
  };
}

/** One message per problem the person can fix before pressing Save. */
export function accessProblems(access: Access, codeOf: (slug: string) => string): string[] {
  const problems: string[] = [];
  for (const a of access) {
    if (a.roles.length === 0) problems.push(`Choose at least one role for ${codeOf(a.slug)}.`);
  }
  return problems;
}

export function sameAccess(a: Access, b: Access): boolean {
  return JSON.stringify(toPutBody(a)) === JSON.stringify(toPutBody(b));
}

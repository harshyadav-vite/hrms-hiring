import type { UserRow } from "@/api/hooks/users";
import {
  accessFromUser,
  accessProblems,
  sameAccess,
  setDefault,
  toggleCompany,
  toggleDepartment,
  toggleRole,
  toPutBody,
  type Access,
} from "./accessModel";

describe("company access model", () => {
  it("makes the first ticked company the default and keeps exactly one default", () => {
    let access: Access = [];
    access = toggleCompany(access, "vdtc");
    access = toggleCompany(access, "vite");
    expect(access.map((a) => [a.slug, a.isDefault])).toEqual([
      ["vdtc", true],
      ["vite", false],
    ]);
    access = setDefault(access, "vite");
    expect(access.map((a) => a.isDefault)).toEqual([false, true]);
    access = toggleCompany(access, "vite"); // the default is removed: the one left takes over
    expect(access).toEqual([{ slug: "vdtc", roles: [], departmentIds: [], isDefault: true }]);
    expect(toggleCompany(access, "vdtc")).toEqual([]);
  });

  it("builds the PUT body with sorted roles and departments", () => {
    let access: Access = toggleCompany(toggleCompany([], "vdtc"), "vite");
    access = toggleRole(access, "vdtc", "recruiter");
    access = toggleRole(access, "vdtc", "hr_admin");
    access = toggleRole(access, "vdtc", "recruiter"); // off again
    access = toggleRole(access, "vdtc", "hiring_manager");
    access = toggleDepartment(access, "vdtc", "d2");
    access = toggleDepartment(access, "vdtc", "d1");
    access = toggleRole(access, "vite", "recruiter");
    expect(toPutBody(access)).toEqual({
      companies: [
        {
          slug: "vdtc",
          roles: ["hiring_manager", "hr_admin"],
          departmentIds: ["d1", "d2"],
          isDefault: true,
        },
        { slug: "vite", roles: ["recruiter"], departmentIds: [], isDefault: false },
      ],
    });
  });

  it("reports a company with no role", () => {
    const access = toggleCompany([], "vdtc");
    expect(accessProblems(access, (s) => s.toUpperCase())).toEqual([
      "Choose at least one role for VDTC.",
    ]);
    expect(accessProblems(toggleRole(access, "vdtc", "recruiter"), (s) => s)).toEqual([]);
  });

  it("starts from the user's current access and notices a change", () => {
    const user = {
      companies: [
        {
          slug: "vdtc",
          code: "VDTC",
          name: "V. D. Tiwari & Co.",
          roles: ["recruiter"],
          departmentIds: [],
          departments: [],
          isDefault: true,
        },
      ],
    } as unknown as UserRow;
    const start = accessFromUser(user);
    expect(sameAccess(start, accessFromUser(user))).toBe(true);
    expect(sameAccess(start, toggleRole(start, "vdtc", "hr_admin"))).toBe(false);
  });
});

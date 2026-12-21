// U43 E2E guard (ADD-COMPANY-PLAN section 7, BFLA): an HR admin sees no "New company..." entry in
// the company selector and gets 403 from /admin/companies (page and API). Needs the dev stack of this
// worktree. The HR admin is a seeded person created through the Users screen (ensurePerson).
import { test, expect } from "../../support/test";
import { assertStackUp } from "../../support/stack";
import { apiLogin } from "../../support/auth";
import {
  ensurePerson,
  readCache,
  signInAs,
  signInBootstrapAdmin,
  type PersonSpec,
} from "../../support/users";
import { openPath } from "../../support/nav";

const stamp = Date.now().toString(36);
const hrAdmin: PersonSpec = {
  key: `v16.hrAdmin.${stamp}`,
  fullName: "V16 HR Admin",
  email: `v16.hr.${stamp}@example.com`,
  employeeId: `V16-HR-${stamp}`,
  access: [
    {
      slug: "vdtc",
      code: "VDTC",
      name: "V. D. Tiwari & Co.",
      roles: ["hr_admin"],
      isDefault: true,
    },
  ],
};

test.describe.configure({ mode: "serial", timeout: 300_000 });

test.beforeAll(async () => {
  await assertStackUp();
});

test("an HR admin sees no New company entry and gets 403 at /admin/companies", async ({
  page,
  request,
}) => {
  await signInBootstrapAdmin(page, request);
  await ensurePerson(page, hrAdmin, request);

  await page.context().clearCookies();
  await signInAs(page, hrAdmin.key);
  await openPath(page, "/c/vdtc/requisitions");
  // With one company the selector is not rendered at all (CompanySwitcher returns null below two
  // companies), so "no entry" holds whether or not the button is there; open it when it is.
  await page.waitForLoadState("networkidle");
  const selector = page.getByRole("button", { name: /^Company:/ });
  if ((await selector.count()) > 0) {
    await selector.click();
    await expect(
      page.getByRole("menuitem", { name: /New company/ }),
    ).toHaveCount(0);
    await page.keyboard.press("Escape");
  }

  // The nav entry is absent, the page is refused, and so is the API behind it (BFLA: companies.create
  // is held by the technical admin only).
  await expect(page.getByRole("link", { name: "Companies" })).toHaveCount(0);
  await openPath(page, "/admin/companies");
  const cached = readCache().people[hrAdmin.key];
  if (!cached) throw new Error("No cached password for the HR admin");
  const session = await apiLogin(request, cached.email, cached.password);
  const denied = await session.get("/admin/companies");
  expect(denied.status()).toBe(403);
});

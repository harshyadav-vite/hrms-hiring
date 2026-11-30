import js from "@eslint/js";
import jsxA11y from "eslint-plugin-jsx-a11y";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

const bannedDateLibs = ["moment", "moment/*", "date-fns", "date-fns/*"];

export default tseslint.config(
  { ignores: ["dist", "coverage", "node_modules"] },
  {
    files: ["**/*.{ts,tsx}"],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: { ecmaVersion: 2023, globals: { ...globals.browser } },
    plugins: { "react-hooks": reactHooks, "jsx-a11y": jsxA11y },
    rules: {
      ...jsxA11y.flatConfigs.recommended.rules,
      // Every jsx-a11y rule in the recommended set is an error (accessibility guide).
      ...Object.fromEntries(
        Object.keys(jsxA11y.flatConfigs.recommended.rules).map((rule) => [rule, "error"]),
      ),
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "error",
      "@typescript-eslint/no-explicit-any": "error",
      "no-restricted-imports": [
        "error",
        {
          paths: [
            { name: "moment", message: "Use dayjs." },
            { name: "date-fns", message: "Use dayjs." },
            { name: "axios", message: "Use the configured client from @/api/client." },
            { name: "xlsx", message: "Import only in src/shared/utils/sheet.ts." },
            { name: "papaparse", message: "Import only in src/shared/utils/sheet.ts." },
          ],
          patterns: [{ group: bannedDateLibs, message: "Use dayjs." }],
        },
      ],
      // Authorisation is by permission key, never by role name (usePermission()).
      "no-restricted-syntax": [
        "error",
        {
          selector:
            "BinaryExpression[operator=/^[!=]==?$/] > MemberExpression[property.name='role']",
          message: "Do not branch on role names; use usePermission(key).",
        },
      ],
    },
  },
  // axios is allowed inside the API layer (and tests of it).
  {
    files: ["src/api/**/*.{ts,tsx}"],
    rules: {
      "no-restricted-imports": [
        "error",
        {
          paths: [
            { name: "moment", message: "Use dayjs." },
            { name: "date-fns", message: "Use dayjs." },
            { name: "xlsx", message: "Import only in src/shared/utils/sheet.ts." },
            { name: "papaparse", message: "Import only in src/shared/utils/sheet.ts." },
          ],
          patterns: [{ group: bannedDateLibs, message: "Use dayjs." }],
        },
      ],
    },
  },
  // xlsx / papaparse are allowed only in the sheet helper.
  {
    files: ["src/shared/utils/sheet.ts"],
    rules: { "no-restricted-imports": "off" },
  },
  {
    files: ["**/*.config.{js,ts}", "vite.config.ts"],
    languageOptions: { globals: { ...globals.node } },
  },
);

// Public surface of the auth/session layer (CONTRACTS 9.3). Import from "@/shared/auth".
export { useAuthStore, type AuthState, type AuthStatus } from "./authStore";
export {
  RequirePermission,
  holdsPermission,
  useCompany,
  useCurrentCompany,
  useGlobalPermission,
  useHasGlobalAccess,
  useMaybeMe,
  useMe,
  usePermission,
  usePermissions,
} from "./permissions";
export { AuthBootstrap } from "./AuthBootstrap";
export { CompanyGate, ProtectedRoute, safeNextPath } from "./guards";
export { logoutMessage } from "./logoutReasons";

import { create } from "zustand";

const SIDEBAR_KEY = "hrms-ui:sidebar-collapsed";

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_KEY) === "1";
  } catch {
    return false;
  }
}

interface UiState {
  /** Sidebar shows icons only. A layout preference, not personal data. */
  sidebarCollapsed: boolean;
  toggleSidebar(): void;
  setSidebarCollapsed(collapsed: boolean): void;
  /** Company slug last opened, so /account and other company-less pages keep the sidebar. */
  lastCompany: string | null;
  setLastCompany(slug: string | null): void;
  commandPaletteOpen: boolean;
  setCommandPaletteOpen(open: boolean): void;
}

export const useUiStore = create<UiState>()((set, get) => ({
  sidebarCollapsed: readCollapsed(),
  toggleSidebar: () => get().setSidebarCollapsed(!get().sidebarCollapsed),
  setSidebarCollapsed: (collapsed) => {
    set({ sidebarCollapsed: collapsed });
    try {
      window.localStorage.setItem(SIDEBAR_KEY, collapsed ? "1" : "0");
    } catch {
      /* storage can be blocked; the preference then lasts for this page only */
    }
  },
  lastCompany: null,
  setLastCompany: (slug) => {
    if (get().lastCompany !== slug) set({ lastCompany: slug });
  },
  commandPaletteOpen: false,
  setCommandPaletteOpen: (open) => set({ commandPaletteOpen: open }),
}));

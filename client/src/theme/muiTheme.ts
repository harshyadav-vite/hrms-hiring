import { createTheme, type Components, type Theme } from "@mui/material/styles";
import { color, density } from "./tokens";

/**
 * MUI theme, dense by default (M01: compact ERP density): every control defaults to size="small",
 * 14 px Inter, focus ring >= 3:1. Colours that must follow company branding read the CSS variables
 * (`var(--brand)`) in the overrides; the palette itself holds the defaults MUI needs for maths.
 * Cormorant Garamond is NOT applied here: only public pages and letters use it (M03), through the
 * `.public-surface` class in globals.css.
 */

const focusRing = {
  outline: "2px solid var(--focus)",
  outlineOffset: 2,
};

const components: Components<Omit<Theme, "components">> = {
  MuiButtonBase: {
    defaultProps: { disableRipple: true },
    styleOverrides: { root: { "&.Mui-focusVisible": focusRing } },
  },
  MuiButton: {
    defaultProps: { size: "small", disableElevation: true },
    styleOverrides: {
      root: { textTransform: "none", fontWeight: 600, borderRadius: density.radius, minHeight: 32 },
    },
    variants: [
      {
        props: { variant: "contained", color: "primary" },
        style: {
          backgroundColor: "var(--brand)",
          color: "var(--on-brand)",
          "&:hover": { backgroundColor: "color-mix(in srgb, var(--brand) 88%, black)" },
          "&.Mui-disabled": { backgroundColor: "var(--surface-3)", color: "var(--ink-4)" },
        },
      },
      {
        props: { variant: "outlined", color: "primary" },
        style: {
          color: "var(--brand-text)",
          borderColor: "var(--line-strong)",
          "&:hover": { backgroundColor: "var(--surface-2)", borderColor: "var(--ink-3)" },
        },
      },
      { props: { variant: "text", color: "primary" }, style: { color: "var(--brand-text)" } },
      {
        props: { variant: "contained", color: "error" },
        style: { backgroundColor: "var(--danger)", color: "#fff" },
      },
      {
        props: { variant: "outlined", color: "error" },
        style: { color: "var(--danger)", borderColor: "var(--danger)" },
      },
    ],
  },
  MuiIconButton: {
    defaultProps: { size: "small" },
    styleOverrides: { root: { color: "var(--ink-2)", borderRadius: density.radius } },
  },
  MuiTextField: { defaultProps: { size: "small", variant: "outlined" } },
  MuiFormControl: { defaultProps: { size: "small" } },
  MuiInputBase: { styleOverrides: { root: { fontSize: "0.875rem", minHeight: 32 } } },
  MuiOutlinedInput: {
    styleOverrides: {
      root: {
        borderRadius: density.radius,
        backgroundColor: "var(--surface)",
        "& .MuiOutlinedInput-notchedOutline": { borderColor: "var(--line-strong)" },
        "&:hover .MuiOutlinedInput-notchedOutline": { borderColor: "var(--ink-3)" },
        "&.Mui-focused .MuiOutlinedInput-notchedOutline": {
          borderColor: "var(--focus)",
          borderWidth: 2,
        },
        "&.Mui-error .MuiOutlinedInput-notchedOutline": { borderColor: "var(--danger)" },
        "&.Mui-disabled": { backgroundColor: "var(--surface-2)" },
        // Form fields are 40 px tall (v1.7): medium inputs get 10 px top and bottom, not 16.5.
        "&.MuiInputBase-multiline:not(.MuiInputBase-sizeSmall)": {
          paddingTop: 10,
          paddingBottom: 10,
        },
      },
      input: {
        "&:not(.MuiInputBase-inputSizeSmall):not(.MuiInputBase-inputMultiline)": {
          paddingTop: 10,
          paddingBottom: 10,
        },
        "&.MuiInputBase-inputSizeSmall": { padding: "5px 10px" },
      },
    },
  },
  MuiInputLabel: { styleOverrides: { root: { color: "var(--ink-2)" } } },
  MuiFormLabel: {
    styleOverrides: {
      root: {
        color: "var(--ink-2)",
        fontWeight: 600,
        fontSize: "0.8125rem",
        "&.Mui-focused": { color: "var(--ink-1)" },
      },
    },
  },
  MuiFormHelperText: {
    styleOverrides: {
      root: {
        color: "var(--ink-3)",
        marginLeft: 0,
        fontSize: "0.75rem",
        "&.Mui-error": { color: "var(--danger)" },
      },
    },
  },
  MuiSelect: { defaultProps: { size: "small" } },
  MuiAutocomplete: { defaultProps: { size: "small" } },
  MuiCheckbox: {
    defaultProps: { size: "small" },
    styleOverrides: {
      root: {
        color: "var(--line-strong)",
        "&.Mui-checked": { color: "var(--brand-text)" },
        "&.Mui-focusVisible": focusRing,
      },
    },
  },
  MuiRadio: {
    defaultProps: { size: "small" },
    styleOverrides: {
      root: { color: "var(--line-strong)", "&.Mui-checked": { color: "var(--brand-text)" } },
    },
  },
  MuiSwitch: {
    defaultProps: { size: "small" },
    styleOverrides: {
      switchBase: {
        "&.Mui-checked": { color: "var(--brand)" },
        "&.Mui-checked + .MuiSwitch-track": { backgroundColor: "var(--brand)", opacity: 0.9 },
      },
      track: { backgroundColor: "var(--ink-4)", opacity: 1 },
    },
  },
  MuiChip: { defaultProps: { size: "small" } },
  MuiTable: { defaultProps: { size: "small" } },
  MuiToggleButton: { defaultProps: { size: "small" } },
  MuiToggleButtonGroup: { defaultProps: { size: "small" } },
  MuiTooltip: {
    defaultProps: { arrow: true },
    styleOverrides: { tooltip: { backgroundColor: "var(--ink-1)", fontSize: "0.75rem" } },
  },
  MuiLink: { styleOverrides: { root: { color: "var(--brand-text)" } } },
  MuiDialog: {
    styleOverrides: { paper: { borderRadius: 8, backgroundImage: "none" } },
  },
  MuiDialogTitle: {
    styleOverrides: { root: { fontSize: "1rem", fontWeight: 600, padding: "14px 20px 8px" } },
  },
  MuiDialogContent: { styleOverrides: { root: { padding: "8px 20px" } } },
  MuiDialogActions: { styleOverrides: { root: { padding: "12px 20px 16px", gap: 4 } } },
  MuiAlert: { styleOverrides: { root: { alignItems: "center", fontSize: "0.875rem" } } },
  MuiMenuItem: { styleOverrides: { root: { minHeight: 32, fontSize: "0.875rem" } } },
  MuiListItemButton: { styleOverrides: { root: { "&.Mui-focusVisible": focusRing } } },
  MuiPaper: { styleOverrides: { root: { backgroundImage: "none" } } },
  MuiBadge: { styleOverrides: { badge: { fontWeight: 700 } } },
};

export const muiTheme = createTheme({
  palette: {
    mode: "light",
    primary: { main: color.brand, contrastText: color.onBrand },
    secondary: { main: color.accent, contrastText: color.onAccent },
    error: { main: color.danger },
    success: { main: color.success },
    warning: { main: color.warning },
    text: { primary: color.ink1, secondary: color.ink3, disabled: color.ink4 },
    background: { default: color.surface2, paper: color.surface },
    divider: color.line,
  },
  shape: { borderRadius: 6 },
  typography: {
    fontFamily: "var(--font-body)",
    htmlFontSize: 16,
    fontSize: density.baseFontPx,
    body1: { fontSize: "0.875rem" },
    body2: { fontSize: "0.8125rem" },
    button: { textTransform: "none", fontWeight: 600 },
    h1: { fontSize: "1.375rem", fontWeight: 600, lineHeight: 1.25 },
    h2: { fontSize: "1.125rem", fontWeight: 600, lineHeight: 1.3 },
    h3: { fontSize: "1rem", fontWeight: 600, lineHeight: 1.3 },
  },
  components,
});

import { IconButton, Tooltip, type IconButtonProps } from "@mui/material";
import { ICONS, type IconName } from "@/shared/icons";

type IconBase = { name: IconName; size?: number; className?: string };

/**
 * An icon is either decorative (hidden from assistive tech, text sits next to it) or meaningful (it
 * must have a label). Leaving both out is a compile error (accessibility guide, section 8).
 */
export type IconProps = IconBase &
  ({ decorative: true; label?: never } | { label: string; decorative?: false });

export function Icon(props: IconProps) {
  const Cmp = ICONS[props.name];
  const size = props.size ?? 18;
  if (props.decorative) {
    return (
      <Cmp
        size={size}
        aria-hidden="true"
        focusable="false"
        {...(props.className ? { className: props.className } : {})}
      />
    );
  }
  return (
    <Cmp
      size={size}
      role="img"
      aria-label={props.label}
      {...(props.className ? { className: props.className } : {})}
    />
  );
}

/** An icon-only button. `label` is required: it is the accessible name and the tooltip. */
export function IconAction(
  // MUI's own `size` ("small" | "medium" | "large") is the button size; `iconSize` is the icon's pixels.
  props: Omit<IconButtonProps, "aria-label" | "children"> & {
    icon: IconName;
    label: string;
    iconSize?: number;
  },
) {
  const { icon, label, iconSize: size, ...rest } = props;
  return (
    <Tooltip title={label}>
      <span className="inline-flex">
        <IconButton aria-label={label} {...rest}>
          <Icon name={icon} decorative {...(size !== undefined ? { size } : {})} />
        </IconButton>
      </span>
    </Tooltip>
  );
}

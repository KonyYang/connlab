import type { ComponentPropsWithRef, ComponentPropsWithoutRef, ReactNode } from "react";
import { UiIcon, type UiIconName } from "./UiIcon";
import "./actions.css";

type ActionProps = ComponentPropsWithRef<"button"> & {
  variant?: "primary" | "secondary" | "quiet" | "risk";
  size?: "compact" | "standard" | "large";
  icon?: UiIconName;
  busy?: boolean;
};

export function ActionButton({
  variant = "secondary", size = "standard", type = "button", icon, busy,
  disabled, children, className = "", ...props
}: ActionProps) {
  return (
    <button {...props} type={type} className={`cl-action ${className}`.trim()}
      data-variant={variant} data-size={size} disabled={disabled || busy} aria-busy={busy}>
      {icon && (busy ? <span className="cl-action-spinner" aria-hidden="true" /> : <UiIcon name={icon} />)}
      {children}
    </button>
  );
}

type IconProps = Omit<ActionProps, "children" | "aria-label"> & { icon: UiIconName; label: string };

export function IconButton({ label, title = label, size = "compact", className = "", ...props }: IconProps) {
  return <ActionButton {...props} size={size} className={`cl-icon-action ${className}`.trim()}
    aria-label={label} title={title} />;
}

export function ActionBar({ label, className = "", children }: {
  label: string; className?: string; children: ReactNode;
}) {
  return <div role="group" aria-label={label} className={`cl-bar ${className}`.trim()}>{children}</div>;
}

type SearchProps = Omit<ComponentPropsWithoutRef<"input">, "type" | "size" | "aria-label"> & { label: string };

export function SearchField({ label, ...props }: SearchProps) {
  return (
    <label className="cl-search">
      <UiIcon name="search" />
      <input {...props} type="search" aria-label={label} />
    </label>
  );
}

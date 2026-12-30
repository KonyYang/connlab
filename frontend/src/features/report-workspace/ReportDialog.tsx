import { useEffect, useRef, type ReactElement } from "react";

export function ReportDialog({ title, busy, compact = false, focusHeading = false, onClose, returnFocusTarget, children }: {
  title: string; busy: boolean; onClose: () => void;
  compact?: boolean; focusHeading?: boolean;
  returnFocusTarget: HTMLElement | null | import("react").RefObject<HTMLElement|null>; children: import("react").ReactNode;
}): ReactElement {
  const dialog = useRef<HTMLElement>(null);
  useEffect(() => {
    const panel = dialog.current;
    panel?.querySelector<HTMLElement>(focusHeading ? "h2" : "button, input, textarea")?.focus();
    return () => {
      window.setTimeout(() => {
        // React may replay this effect while the dialog is still mounted.
        const target=returnFocusTarget && 'current' in returnFocusTarget ? returnFocusTarget.current : returnFocusTarget;
        if (!panel?.isConnected && target?.isConnected) target.focus();
      }, 0);
    };
  }, [returnFocusTarget, focusHeading]);
  return <div className="report-workspace-dialog-backdrop">
    <section ref={dialog} className={`report-workspace-dialog${compact ? " report-workspace-equipment-review" : ""}`} role="dialog" aria-modal="true" aria-label={title}
      onKeyDown={(event) => {
        if (event.key === "Escape" && !busy) onClose();
        if (event.key !== "Tab") return;
        const controls = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(
          "button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), summary"))
          .filter(control=>!control.closest('details:not([open])') || control.matches('summary'));
        const first = controls[0], last = controls.at(-1);
        if (!first) { event.preventDefault(); return; }
        if (event.shiftKey && (document.activeElement === first || document.activeElement?.tagName === "H2") && last) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }}>
      <h2 tabIndex={focusHeading ? -1 : undefined}>{title}</h2>
      {children}
    </section>
  </div>;
}

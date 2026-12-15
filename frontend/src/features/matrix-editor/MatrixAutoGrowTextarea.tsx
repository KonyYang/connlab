import { useLayoutEffect, useRef, type ReactElement, type TextareaHTMLAttributes } from "react";

type MatrixAutoGrowTextareaProps = {
  id?: string;
  ariaLabel: string;
  className?: string;
  errorMessage?: string;
  value: string;
  disabled?: boolean;
  onFocus?: () => void;
  onChange: (value: string) => void;
};

// Older WebViews require measuring. Reset all changed cells before reading any heights
// so mounting a large matrix never alternates layout reads and writes per cell.
const pending = new Set<HTMLTextAreaElement>();

function fitPendingCells(): void {
  const cells = Array.from(pending);
  pending.clear();
  for (const cell of cells) cell.style.height = "auto";
  const heights = cells.map((cell) => cell.scrollHeight + 4);
  cells.forEach((cell, index) => {
    cell.style.height = heights[index] + "px";
  });
}

function MeasuredTextarea(props: TextareaHTMLAttributes<HTMLTextAreaElement>): ReactElement {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const cell = ref.current;
    if (!cell) return;
    if (!pending.size) queueMicrotask(fitPendingCells);
    pending.add(cell);
    return () => { pending.delete(cell); };
  }, [props.value]);
  return <textarea ref={ref} {...props} />;
}

export function MatrixAutoGrowTextarea({
  id,
  ariaLabel,
  className,
  errorMessage,
  value,
  disabled = false,
  onFocus,
  onChange,
}: MatrixAutoGrowTextareaProps): ReactElement {
  const native = typeof CSS !== "undefined" && CSS.supports?.("field-sizing", "content");
  const Textarea = native ? "textarea" : MeasuredTextarea;
  return (
    <Textarea
      id={id}
      style={native ? { fieldSizing: "content" } : undefined}
      aria-label={ariaLabel}
      aria-invalid={Boolean(errorMessage) || undefined}
      aria-description={errorMessage || undefined}
      className={
        className
          ? `matrix-editor-inline-textarea ${className}`
          : "matrix-editor-inline-textarea"
      }
      rows={1}
      disabled={disabled}
      title={errorMessage || undefined}
      value={value}
      onFocus={onFocus}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

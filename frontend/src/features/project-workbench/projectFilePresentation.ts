import type { ProjectFileOperation } from "../../api/client";

export function relativeLocation(value: string | null) {
  if (!value || /^[a-z]:|^[/\\]/i.test(value) || value.split(/[/\\]/).includes("..")) return null;
  return value;
}

export function safeMessage(value: string) {
  // File guidance may include private paths or diagnostics intended for the local log.
  return value.replace(/(?:[a-z]:[\\/]|\\\\)[^\n]*|Traceback[\s\S]*|\[(?:Windows error|Office HRESULT|Stage:|Diagnostic ID:)[\s\S]*/gi, "").trim() || "Review file conditions and try again.";
}

export function filesLabel(count: number) {
  return count + (count === 1 ? " file" : " files");
}

export function completedTitle(operation: ProjectFileOperation) {
  const generated = operation.summary?.generated ?? operation.items.filter(item => item.status === "completed" && item.outcome === "generated").length;
  const replaced = operation.summary?.replaced ?? operation.items.filter(item => item.status === "completed" && item.outcome === "replaced").length;
  const failed = operation.summary?.failed ?? operation.items.filter(item => item.status === "failed").length;
  const needsInput = operation.summary?.needs_input ?? operation.items.filter(item => item.status === "needs_input").length;
  const totals = [];
  if (generated) totals.push(filesLabel(generated) + " generated");
  if (replaced) totals.push(filesLabel(replaced) + " replaced");
  if (needsInput) totals.push(needsInput + " needing input");
  if (failed) totals.push(failed + " failed");
  if (operation.outcome === "partial" && !needsInput && !failed) totals.push("Check file details");
  return totals.join(" · ") || "No files generated";
}

import { useEffect, useState } from "react";
import { listStandardWorksheets } from "../../api/settingsResources";

type Options = {path: string; names: string[]; warning?: string};

export function useWorksheetOptions(candidate: string) {
  const path = candidate.trim();
  const [result, setResult] = useState<Options>();
  useEffect(() => {
    setResult(undefined);
    if (!path) return;
    let active = true;
    const timer = window.setTimeout(async () => {
      try {
        const response = await listStandardWorksheets(path);
        if (active) setResult({path, names: response.sheet_names});
      } catch {
        if (active) setResult({path, names: [], warning: "Cannot list worksheets. Check the path or enter a name manually."});
      }
    }, 300);
    return () => {active = false; window.clearTimeout(timer);};
  }, [path]);
  return result?.path === path ? result : undefined;
}

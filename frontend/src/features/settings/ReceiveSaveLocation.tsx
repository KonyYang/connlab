import { useEffect, useState } from "react";
import { getReceiptRuntime, pickReceiptFolder, setReceiptDestination, type ReceiptRuntime } from "../../api/materialReceipts";
import { SettingsLocationRow, type EditorControls } from "./SettingsLocationRow";

export function ReceiveSaveLocation(controls: EditorControls) {
  const [runtime, setRuntime] = useState<ReceiptRuntime>();
  const [reload, setReload] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setLoading(true);
    void getReceiptRuntime().then(value => {
      if (active) { setRuntime(value); setError(""); }
    }).catch(cause => { if (active) setError((cause as Error).message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [reload]);
  const offline = runtime?.configured && !runtime.available;
  return <SettingsLocationRow {...controls} label="Materials library" icon="library" folder
    path={runtime?.root_path ?? ""} disabled={loading || !runtime} checking={loading}
    warning={error || (offline ? "Choose an available Materials library folder." : "")}
    onRetry={() => setReload(value => value + 1)}
    onSave={async ({path}) => setRuntime(await setReceiptDestination(path))}
    onBrowse={pickReceiptFolder} />;
}

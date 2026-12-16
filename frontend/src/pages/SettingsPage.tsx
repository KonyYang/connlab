import {getRuntimeEnvironment} from "../runtimeEnvironment";
import { useState, type ReactElement } from "react";
import {
  downloadSupportDiagnosticBundle,
  type ExternalResource
} from "../api/client";
import { ErrorMessage } from "../components/common/ErrorMessage";
import { LoadingState } from "../components/common/LoadingState";
import { ActionButton } from "../components/common/Actions";
import { UiIcon } from "../components/common/UiIcon";
import { SettingsExternalResourcesPanel } from "../features/settings/SettingsExternalResourcesPanel";
import "../settings.css";
import { useSettingsResources } from "../features/settings/useSettingsResources";

export function SettingsPage(): ReactElement {
  const runtime = getRuntimeEnvironment();
  const storageWarnings = runtime?.storage_warnings ?? [];
  const showDefaultLocations = runtime?.environment === "release" && !runtime.storage_locations;
  const settings = useSettingsResources(showDefaultLocations);
  const {resources, loading, error} = settings;
  const [exportingDiagnostics, setExportingDiagnostics] = useState(false);
  const [diagnosticsMessage, setDiagnosticsMessage] = useState<string | null>(null);

  async function handleExportDiagnostics(): Promise<void> {
    setExportingDiagnostics(true);
    setDiagnosticsMessage(null);
    try {
      const result = await downloadSupportDiagnosticBundle();
      const objectUrl = window.URL.createObjectURL(result.blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = result.fileName ?? "ConnLab_Diagnostics.zip";
      anchor.click();
      window.URL.revokeObjectURL(objectUrl);
      setDiagnosticsMessage("Diagnostic package downloaded.");
    } catch (err) {
      setDiagnosticsMessage(`Unable to export diagnostics: ${(err as Error).message}`);
    } finally {
      setExportingDiagnostics(false);
    }
  }

  return (
    <section className="settings-page">
      {storageWarnings.length > 0 && (
        <div className="settings-panel settings-storage" role="alert">
          <strong>Storage needs attention</strong>
          <ul>{storageWarnings.map(warning => <li key={warning}>{warning}</li>)}</ul>
        </div>
      )}
      {loading && <LoadingState label="Loading settings" />}
      {error && <ErrorMessage message={error} />}

      {!loading && (
        <SettingsExternalResourcesPanel {...settings}
          showDefaultLocations={showDefaultLocations}
          resources={showDefaultLocations ? withDefaultLocations(resources) : resources}
        />
      )}
      <section>
        <h2>System &amp; support</h2>
        <div className="setting-list">
          <article className="setting-row">
            <span className="setting-symbol"><UiIcon name="diagnostics" /></span>
            <strong className="setting-title">Diagnostics</strong>
            <div className="setting-value">
              <span>Recent logs and release details. Excludes project files, the database and settings files.</span>
              {diagnosticsMessage && <span className="setting-status" role="status">{diagnosticsMessage}</span>}
            </div>
            <div className="setting-actions">
              <ActionButton icon="download" busy={exportingDiagnostics} onClick={() => void handleExportDiagnostics()}>
                {exportingDiagnostics ? "Exporting…" : "Export diagnostics"}
              </ActionButton>
            </div>
          </article>
        </div>
      </section>
    </section>
  );
}

function withDefaultLocations(resources: ExternalResource[]):ExternalResource[]{
 const defaults=getRuntimeEnvironment()?.default_output_paths;
 if(!defaults)return resources;
 const rows=[...resources];
 for(const [resource_type,purpose] of [["project_output_root","Projects"],["temporary_materials_root","TemporaryMaterials"]] as const){
  if(!rows.some(row=>row.resource_type===resource_type)) rows.push({resource_id:`default-${resource_type}`,resource_type,path:defaults[purpose],active:true,validation_status:"not_validated",last_validated_at:null,validation_failure_reason:null,worksheet_name:null});
 }
 return rows;
}

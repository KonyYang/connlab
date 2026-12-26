import {getRuntimeEnvironment} from "../runtimeEnvironment";
import { type ReactElement } from "react";
import {
  type ExternalResource
} from "../api/client";
import { ErrorMessage } from "../components/common/ErrorMessage";
import { LoadingState } from "../components/common/LoadingState";
import {SettingsDiagnostics} from "./SettingsDiagnostics";
import { SettingsExternalResourcesPanel } from "../features/settings/SettingsExternalResourcesPanel";
import "../settings.css";
import { useSettingsResources } from "../features/settings/useSettingsResources";

export function SettingsPage(): ReactElement {
  const runtime = getRuntimeEnvironment();
  const storageWarnings = runtime?.storage_warnings ?? [];
  const showDefaultLocations = runtime?.environment === "release" && !runtime.storage_locations;
  const settings = useSettingsResources(showDefaultLocations);
  const {resources, loading, error} = settings;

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
          <SettingsDiagnostics />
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

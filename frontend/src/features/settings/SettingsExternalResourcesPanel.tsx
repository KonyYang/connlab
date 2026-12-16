import { useState } from "react";
import { pickExternalResourcePath, type ExternalResource, type ExternalResourceType } from "../../api/client";
import { hasDesktopPathPickerBridge, pickExternalResourcePathFromDesktop } from "../../desktop/pathPickerBridge";
import { buildSettingsResourceRows } from "./settingsSelectors";
import { ReceiveSaveLocation } from "./ReceiveSaveLocation";
import { SettingsLocationRow } from "./SettingsLocationRow";
import type { useSettingsResources } from "./useSettingsResources";

type Props = Pick<ReturnType<typeof useSettingsResources>,
  "handleSave" | "handlePathChange" | "pathValidationMessages" | "retry" | "checking" | "cancelEdit"> & {
  showDefaultLocations: boolean;
  resources: ExternalResource[];
};

async function browse(type: ExternalResourceType) {
  if (hasDesktopPathPickerBridge()) return pickExternalResourcePathFromDesktop(type);
  return (await pickExternalResourcePath(type)).path;
}

export function SettingsExternalResourcesPanel(props: Props) {
  const [editing, setEditing] = useState("");
  const rows = buildSettingsResourceRows(props.resources, props.showDefaultLocations);
  function editor(id: string) {
    return {
      editing: editing === id,
      open: () => setEditing(id),
      close: () => setEditing(current => current === id ? "" : current)
    };
  }
  return <>{[...new Set(rows.map(row => row.category))].map(category =>
    <section key={category}>
      <h2>{category}</h2>
      <div className="setting-list">
        {category === "Storage & folders" && props.showDefaultLocations &&
          <ReceiveSaveLocation {...editor("materials")} />}
        {rows.filter(row => row.category === category).map(row => {
          const type = row.resourceType;
          return <SettingsLocationRow key={type} {...editor(type)}
            label={row.label} icon={row.icon} folder={row.expectedKind === "Folder"}
            path={row.path} worksheet={row.worksheetName}
            warning={props.pathValidationMessages[type]} checking={props.checking === type}
            onRetry={() => props.retry(type)}
            onChange={() => props.handlePathChange(type)}
            onCancel={() => props.cancelEdit(type)}
            onBrowse={() => browse(type)}
            onSave={({path, sheet}) => props.handleSave(type, {
              path, active: true, ...(type === "standard_record_excel" ? {worksheet_name: sheet || null} : {})
            })} />;
        })}
      </div>
    </section>
  )}</>;
}

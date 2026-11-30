import { useState } from "react";
import type { ProjectFileAction, ProjectFileKey, ProjectFilesPreview } from "../../api/client";
import { UiIcon } from "../../components/common/UiIcon";
import { relativeLocation, safeMessage } from "./projectFilePresentation";

type FileItem = ProjectFilesPreview["items"][number];
type ChoiceProps = {
  items: FileItem[];
  actions: Partial<Record<ProjectFileKey, ProjectFileAction>>;
  locked: boolean;
  onChange: (key: ProjectFileKey, action: ProjectFileAction) => void;
};

const groupNames = {
  ready: "Ready to generate",
  existing: "Existing files",
  needsInput: "Needs input",
  notNeeded: "Not needed for this project",
} as const;
type FileGroup = keyof typeof groupNames;

function groupFor(item: FileItem): FileGroup {
  if (item.status === "not_applicable") return "notNeeded";
  if (item.source_token && item.status === "ready") return "ready";
  if (item.source_token && item.status === "exists") return "existing";
  return "needsInput";
}

function LabFields({fields}: {fields: Record<string, string>}) {
  return <details className="project-files-lab-fields">
    <summary>View lab fields</summary>
    <dl>{Object.entries(fields).map(([label, value]) =>
      <div key={label}>
        <dt>{label}</dt>
        <dd>{value || (label === "Estimated Completion Date"
          ? "Confirm plan dates in Matrix Editor."
          : "Complete and confirm Basic Information.")}</dd>
      </div>
    )}</dl>
  </details>;
}

function FileChoice({item, group, action, locked, onChange}: {
  item: FileItem; group: FileGroup; action: ProjectFileAction;
} & Pick<ChoiceProps, "locked" | "onChange">) {
  const selectable = group === "ready" || group === "existing";
  const location = relativeLocation(item.target_path);
  const name = <span className="project-files-choice-name">
    <strong>{item.label}</strong>
    {location && <small>{location}</small>}
  </span>;
  return <li className="project-files-choice-row">
    {selectable
      ? <label className="project-files-choice">
          <input type="checkbox" aria-label={group === "existing" ? `Back up and replace ${item.label}` : item.label}
            checked={action !== "skip"} disabled={locked}
            onChange={event => onChange(item.key, event.target.checked
              ? group === "existing" ? "replace_with_backup" : "generate_missing"
              : "skip")}/>
          {name}
        </label>
      : name}
    {group === "needsInput" && item.status === "exists" && <p>Existing file · cannot update</p>}
    {!selectable && item.message && <p>{safeMessage(item.message)}</p>}
    {item.warnings.map((warning, index) => <p className="project-files-row-warning" key={index}>{safeMessage(warning)}</p>)}
    {item.application_fields && Object.keys(item.application_fields).length > 0 && <LabFields fields={item.application_fields}/>}
  </li>;
}

export function ProjectFileChoices({items, actions, locked, onChange}: ChoiceProps) {
  const [showExistingInitially] = useState(() => Object.values(actions).includes("replace_with_backup"));
  const groups: Record<FileGroup, FileItem[]> = {ready: [], existing: [], needsInput: [], notNeeded: []};
  for (const item of items) groups[groupFor(item)].push(item);
  if (items.length === 0) return <p className="project-files-muted">No project files are available.</p>;
  return <div className="project-files-choices">
    {(Object.keys(groupNames) as FileGroup[]).map(group => {
      const files = groups[group];
      if (!files.length) return null;
      const title = <>{groupNames[group]} <span className="project-files-count">{files.length}</span></>;
      const list = <ul className="project-files-choice-list">{files.map(item =>
        <FileChoice key={item.key} item={item} group={group} locked={locked}
          action={actions[item.key] ?? "skip"} onChange={onChange}/>
      )}</ul>;
      if (group === "ready") return <section className="project-files-ready" key={group}>
        <h3>{title}</h3>{list}
      </section>;
      const open = (group === "needsInput" && groups.ready.length === 0) || (group === "existing" && showExistingInitially);
      return <details className={`project-files-group group-${group}`} key={group} open={open}>
        <summary>{title}<UiIcon name="chevron-down"/></summary>
        {group === "existing" && <p className="project-files-muted">Select files to back up and replace.</p>}
        {list}
      </details>;
    })}
  </div>;
}

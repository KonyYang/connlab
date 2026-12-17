import { useEffect, useRef, useState } from "react";
import { openClosedProjectFolder, openLocalProjectFolder, openPublicProjectFolder } from "../../api/client";
import { UiIcon } from "../../components/common/UiIcon";

const openFolder = {
  local: (id: string) => openLocalProjectFolder(id),
  open: (id: string) => openPublicProjectFolder(id),
  closed: (id: string) => openClosedProjectFolder(id),
};

export type ProjectFolderShortcut = {
  label: string;
  location: keyof typeof openFolder;
  projectId?: string;
  path?: string | null;
  available: boolean;
};

// Use the registered-folder endpoints after a successful Workspace action.
export async function openProjectFolderAfterAction(location: keyof typeof openFolder, projectId: string): Promise<string | null> {
  try {
    const result = await openFolder[location](projectId);
    if (result.project_id === projectId && result.status === "opened") return null;
    return result.project_id === projectId && result.message
      ? result.message : "Use the folder path to open it in File Explorer.";
  } catch {
    return "Check the folder connection or open the path in File Explorer.";
  }
}

export function ProjectFolderRowHeading({ title, shortcut, onUnavailable }: {
  title: string;
  shortcut?: ProjectFolderShortcut;
  onUnavailable: () => void;
}) {
  return shortcut ? (
    <FolderHeadingWithShortcut key={`${shortcut.projectId}:${shortcut.location}`}
      title={title} shortcut={shortcut} onUnavailable={onUnavailable} />
  ) : (
    <div className="runtime-console-folder-operation-title"><h3>{title}</h3></div>
  );
}

function FolderHeadingWithShortcut({ title, shortcut, onUnavailable }: {
  title: string;
  shortcut: ProjectFolderShortcut;
  onUnavailable: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [opening, setOpening] = useState(false);
  const active = useRef(false);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  async function open(): Promise<void> {
    if (!shortcut.projectId || !shortcut.available || opening) return;
    setError(null);
    setOpening(true);
    try {
      const result = await openFolder[shortcut.location](shortcut.projectId);
      if (!active.current) return;
      if (result.status !== "opened") setError(result.message);
      if (result.status === "blocked") onUnavailable();
    } catch (err) {
      if (active.current) setError(err instanceof Error ? err.message : "Could not open the folder.");
    } finally {
      if (active.current) setOpening(false);
    }
  }

  return (
    <>
      <div className="runtime-console-folder-operation-title">
        <h3>{title}</h3>
        <button className="runtime-console-folder-operation-icon runtime-console-folder-operation-icon-button"
          type="button" aria-label={shortcut.label} title={shortcut.label}
          disabled={!shortcut.projectId || !shortcut.available || opening} onClick={() => void open()}>
          <UiIcon name="folder" />
        </button>
      </div>
      {error && <small role="alert" className="project-folder-open-error">{error}</small>}
    </>
  );
}

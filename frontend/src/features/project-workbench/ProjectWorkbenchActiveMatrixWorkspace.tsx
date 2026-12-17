import type { ReactElement } from "react";
import { ProjectWorkbenchExecutionConsole } from "./ProjectWorkbenchExecutionConsole";
import type { ProjectRuntimeConsoleModel } from "./useProjectRuntimeConsoleModel";

type ProjectWorkbenchActiveMatrixWorkspaceProps = {
  projectId: string;
  preview: NonNullable<ProjectRuntimeConsoleModel["activeMatrixPreview"]>;
  lifecycle: ProjectRuntimeConsoleModel["lifecycle"];
};

export function ProjectWorkbenchActiveMatrixWorkspace({
  projectId,
  preview,
  lifecycle,
}: ProjectWorkbenchActiveMatrixWorkspaceProps): ReactElement {
  return (
    <section className="runtime-console-active-matrix" aria-label="Test Execution Workspace">
      <section className="runtime-console-workbench-canvas">
        <ProjectWorkbenchExecutionConsole
          projectId={projectId}
          preview={preview}
          lifecycle={lifecycle}
          children={null}
        />
      </section>
    </section>
  );
}

export function deriveActiveMatrixFolderCommand({
  activeMatrixAuthorityReady,
  confirmedFeeLatest,
  creatingFolder,
  projectFolderBlocker,
}: {
  activeMatrixAuthorityReady: boolean;
  confirmedFeeLatest: ProjectRuntimeConsoleModel["confirmedFeeLatest"];
  creatingFolder: boolean;
  projectFolderBlocker?: string | null;
}): {
  disabled: boolean;
  disabledReason?: string;
} {
  const hasCurrentFeeAuthority = confirmedFeeLatest?.status === "current";
  if (creatingFolder) {
    return {
      disabled: true,
      disabledReason: "Generating project folder...",
    };
  }
  if (!activeMatrixAuthorityReady) {
    return {
      disabled: true,
      disabledReason: "Confirm Matrix before generating the project folder.",
    };
  }
  if (!hasCurrentFeeAuthority) {
    return {
      disabled: true,
      disabledReason: "Update Fee before generating the project folder.",
    };
  }
  if (projectFolderBlocker) {
    return {
      disabled: true,
      disabledReason: projectFolderBlocker,
    };
  }
  return {
    disabled: false,
  };
}

import type { ReactElement } from "react";
import { ProjectBasicInformationSummaryCard } from "../project-basic-information/ProjectBasicInformationSummaryCard";
import { ProjectWorkbenchExecutionConsole } from "./ProjectWorkbenchExecutionConsole";
import type { ProjectLifecycleReadonlyView } from "../project-lifecycle/projectLifecycleReadonlyModel";
import type { PublicFolderWorkflowOperationType } from "../../api/client";
import type {
  ProjectFolderTaskActionTarget,
  ProjectFolderTaskRow,
} from "./projectFolderTaskSelectors";
import {
  ProjectFolderActionsSurface,
  type ProjectFolderHeaderAction,
} from "./ProjectFolderTaskList";
import { ProjectFileEncryptionAction } from "./ProjectFileEncryptionAction";
import type { ProjectRuntimeConsoleModel } from "./useProjectRuntimeConsoleModel";

type ProjectWorkbenchActiveMatrixWorkspaceProps = {
  effectiveFolderReady: boolean;
  localFolderAvailable: boolean;
  onProjectFolderTaskAction: (actionTarget: ProjectFolderTaskActionTarget) => void;
  onProjectFolderTaskConfirm: (operation: PublicFolderWorkflowOperationType, approveUpdates?: boolean) => void;
  onProjectFolderTaskCancel: (operation: PublicFolderWorkflowOperationType) => void;

  projectFolderTasks: ProjectFolderTaskRow[];
  projectFolderHeaderAction: ProjectFolderHeaderAction;
  projectId: string;
  registeredLtrNumber: string | null;
  basicInformation: ProjectRuntimeConsoleModel["basicInformation"];
  basicInformationLoading: ProjectRuntimeConsoleModel["basicInformationLoading"];
  basicInformationError: ProjectRuntimeConsoleModel["basicInformationError"];
  lifecycleReadonlyView: ProjectLifecycleReadonlyView;
  preview: NonNullable<ProjectRuntimeConsoleModel["activeMatrixPreview"]>;
  lifecycle: ProjectRuntimeConsoleModel["lifecycle"];
};

export function ProjectWorkbenchActiveMatrixWorkspace({
  effectiveFolderReady,
  localFolderAvailable,
  onProjectFolderTaskAction,
  onProjectFolderTaskConfirm,
  onProjectFolderTaskCancel,

  projectFolderTasks,
  projectFolderHeaderAction,
  projectId,
  registeredLtrNumber,
  basicInformation,
  basicInformationLoading,
  basicInformationError,
  lifecycleReadonlyView,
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
        >
          <ProjectFolderActionsSurface
            tasks={projectFolderTasks}
            headerAction={projectFolderHeaderAction}
            onTaskAction={onProjectFolderTaskAction}
            onTaskConfirm={onProjectFolderTaskConfirm}
            onTaskCancel={onProjectFolderTaskCancel}
            readonlyReason={
              lifecycleReadonlyView.readonly ? lifecycleReadonlyView.message : undefined
            }
            footerAction={
              <ProjectFileEncryptionAction
                projectId={projectId}
                available={effectiveFolderReady}
                folderAvailable={localFolderAvailable}
                onFolderUnavailable={() => onProjectFolderTaskAction("folder_availability_refresh")}
                readonlyReason={lifecycleReadonlyView.readonly ? lifecycleReadonlyView.message : undefined}
              />
            }
          />
          <ProjectBasicInformationSummaryCard
            projectId={projectId}
            basicInformation={basicInformation}
            registeredLtrNumber={registeredLtrNumber}
            loading={basicInformationLoading}
            error={basicInformationError}
          />
        </ProjectWorkbenchExecutionConsole>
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

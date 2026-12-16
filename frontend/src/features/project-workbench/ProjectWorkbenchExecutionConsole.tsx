import type { ReactElement, ReactNode } from "react";
import { ProjectWorkbenchMatrixProjectionPanel } from "./ProjectWorkbenchMatrixProjectionPanel";
import type { ProjectRuntimeConsoleModel } from "./useProjectRuntimeConsoleModel";

export function ProjectWorkbenchExecutionConsole({
  projectId,
  preview,
  lifecycle,
  children,
}: {
  projectId: string;
  preview: NonNullable<ProjectRuntimeConsoleModel["activeMatrixPreview"]>;
  lifecycle: ProjectRuntimeConsoleModel["lifecycle"];
  children: ReactNode;
}): ReactElement {
  return (
    <div className="wb-content">
      <div className="wb-matrix-main">
        <ProjectWorkbenchMatrixProjectionPanel
          key={preview.confirmed_matrix_id}
          projectId={projectId}
          preview={preview}
          lifecycle={lifecycle}
        />
      </div>
      <div className="wb-management">{children}</div>
    </div>
  );
}

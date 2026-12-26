import type { ReactElement } from "react";
import { ErrorMessage } from "../components/common/ErrorMessage";
import { ProjectWorkbenchLayout } from "../features/project-workbench/ProjectWorkbenchLayout";
import { useProjectWorkbenchModel } from "../features/project-workbench/useProjectWorkbenchModel";
import { selectProjectRuntimeConsoleModel } from "../features/project-workbench/useProjectRuntimeConsoleModel";
import type { Project } from "../api/client";
import { OverviewVisit, useOverviewReturn } from "../features/project-workbench/overviewReads";
import "../workbench.css";
import "../features/project-workbench/workbenchShell.css";
import "../features/project-workbench/workbenchMatrix.css";

type ProjectWorkbenchPageProps = {
  projectId: string;
  entryProject?: Project;
  onBack: () => void;
  onOpenMatrixEditor: () => void;
  onOpenFeeEvaluation: () => void;
  onOpenBasicInformation: (reviewField?: string) => void;
  onOpenReportWorkspace: () => void;
  onOpenSettings: () => void;
  onBrowseProjectFiles?: (memberId: string) => void;
};

export function ProjectWorkbenchPage({
  projectId,
  entryProject,
  onBack,
  onOpenMatrixEditor,
  onOpenFeeEvaluation,
  onOpenBasicInformation,
  onOpenReportWorkspace,
  onOpenSettings
}: ProjectWorkbenchPageProps): ReactElement {
  const visit = useOverviewReturn(projectId);
  const model = useProjectWorkbenchModel(projectId, entryProject, () => visit.current?.completion);
  const runtimeModel = selectProjectRuntimeConsoleModel(model);

  if (!model.project && !model.error) {
    return <section className="workbench-page" aria-busy="true" />;
  }

  return (
    <section className="workbench-page">
      {model.error && <ErrorMessage message={model.error} />}
      {model.project?.project_id === projectId && <OverviewVisit.Provider value={visit.current}>
        <ProjectWorkbenchLayout
          runtimeModel={runtimeModel}
          onBack={onBack}
          onOpenMatrixEditor={onOpenMatrixEditor}
          onOpenFeeEvaluation={onOpenFeeEvaluation}
          onOpenBasicInformation={onOpenBasicInformation}
          onOpenReportWorkspace={onOpenReportWorkspace}
          onOpenSettings={onOpenSettings}
          project={model.project}
        />
      </OverviewVisit.Provider>}
    </section>
  );
}

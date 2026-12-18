import { useEffect, useState } from "react";
import { getProject, getProjectBasicInformation, listProjectLtrs, type Project } from "../api/client";
import { buildProjectIdentityLine } from "../features/projectIdentity";
import { hasStepIdentity, isResultsRoute, readStepLink } from "../features/report-workspace/stepLink";
import { ReportHeader } from "../features/report-workspace/ReportLayout";
import { ReportWorkspace } from "../features/report-workspace/ReportWorkspace";
import "../workbench.css";
import "../features/report-workspace/reportWorkspaceControls.css";

type ProjectReportWorkspacePageProps = {
  projectId: string;
  entryProject?: Project;
  onBackToWorkbench: () => void;
  onOpenBasicInformation?: () => void;
  returnToHeader?: boolean;
  onHeaderReturned?: () => void;
};

// The router remounts this page for a new project or query. A step link
// supplies an initial position, never a different report session.
export function ProjectReportWorkspacePage({
  projectId, entryProject, onBackToWorkbench, onOpenBasicInformation, returnToHeader, onHeaderReturned,
}: ProjectReportWorkspacePageProps) {
  const [search] = useState(() => window.location.search);
  const [step] = useState(() => readStepLink(projectId, search));
  const invalid = !step && hasStepIdentity(search);
  const [identity, setIdentity] = useState<{ projectId: string; label: string } | null>(null);

  useEffect(() => {
    if (invalid) return;
    let active = true;
    // Labels must not block report operations when an optional context lookup is unavailable.
    void Promise.allSettled([
      entryProject?.project_id === projectId ? entryProject : getProject(projectId),
      listProjectLtrs(projectId),
      getProjectBasicInformation(projectId),
    ]).then(([projectResult, ltrResult, basicResult]) => {
      if (!active) return;
      const project = projectResult.status === "fulfilled" ? projectResult.value : null;
      const latestLtr = ltrResult.status === "fulfilled" ? ltrResult.value.at(-1)?.ltr_number : null;
      const confirmed = basicResult.status === "fulfilled" ? basicResult.value.latest_confirmed?.values : null;
      const product = confirmed?.product_description?.trim();
      const testItem = confirmed?.test_item?.trim();
      const label = buildProjectIdentityLine({
        project: project ? {
          ...project,
          sample_description: product || project.sample_description,
          test_item: testItem || project.test_item,
        } : null,
        latestLtr,
        projectId,
        productFallback: product,
        testItemFallback: testItem,
      });
      setIdentity({ projectId, label });
    });
    return () => { active = false; };
  }, [projectId, entryProject, invalid]);

  if (invalid) return <section className="report-workspace-page">
    <ReportHeader identity={entryProject?.project_no || projectId} back={onBackToWorkbench}/>
    <p role="alert">Incomplete or ambiguous step link. Return to Workspace and select the step again.</p>
  </section>;

  return <ReportWorkspace onOpenBasicInformation={onOpenBasicInformation}
    returnToHeader={returnToHeader} onHeaderReturned={onHeaderReturned}
    evidenceStep={step} initialChapter={!returnToHeader && isResultsRoute(search) ? 6 : undefined}
    identityLabel={identity?.projectId === projectId ? identity.label : "Connector Project"}
    onBack={onBackToWorkbench}
    projectId={projectId}
  />;
}

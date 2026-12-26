import { useEffect, useMemo, useState } from "react";
import { getProject, getProjectBasicInformation, listProjectLtrs, type Project } from "../api/client";
import { buildProjectIdentityLine } from "../features/projectIdentity";
import { hasStepIdentity, isResultsRoute, readStepLink } from "../features/report-workspace/stepLink";
import { useReportVisit } from "../features/report-workspace/ReportVisit";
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

// Step links change the target within this project's existing editor.
export function ProjectReportWorkspacePage({
  projectId, entryProject, onBackToWorkbench, onOpenBasicInformation, returnToHeader, onHeaderReturned,
}: ProjectReportWorkspacePageProps) {
  const visit=useReportVisit();
  const [search,setSearch]=useState(()=>window.location.search);
  const query=window.location.search;
  const active=visit?.active ?? true;
  const explicit=active && hasStepIdentity(query);
  const invalid=explicit && !readStepLink(projectId,query);
  const [started,setStarted]=useState(!invalid);
  const [heldQuery,hold]=useState('');
  if (!active && heldQuery) hold('');
  if (explicit && !invalid && visit?.activity.holdTarget && query!==search && query!==heldQuery) hold(query);
  if (active && !invalid && !started) setStarted(true);
  if (explicit && !invalid && !visit?.activity.holdTarget && query!==heldQuery && query!==search) setSearch(query);
  const step=useMemo(()=>readStepLink(projectId,search),[projectId,search]);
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

  if (!started) return active ? <section className="report-workspace-page">
    <ReportHeader identity={entryProject?.project_no || projectId} back={onBackToWorkbench}/>
    <p role="alert">Incomplete or ambiguous step link. Return to Workspace and select the step again.</p>
  </section> : null;

  return <>
    {active && heldQuery && visit?.activity.holdTarget && <p role="status">
      Finish the current report edit before opening another step from Workspace.
    </p>}
    {invalid && <p role="alert">Incomplete or ambiguous step link. Return to Workspace and select the step again.</p>}
    <ReportWorkspace onOpenBasicInformation={onOpenBasicInformation}
    returnToHeader={returnToHeader} onHeaderReturned={onHeaderReturned}
    evidenceStep={step} initialChapter={!returnToHeader && isResultsRoute(search) ? 6 : undefined}
    identityLabel={identity?.projectId === projectId ? identity.label : "Connector Project"}
    onBack={onBackToWorkbench}
    projectId={projectId}
  /></>;
}

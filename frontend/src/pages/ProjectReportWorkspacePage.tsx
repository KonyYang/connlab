import { lazy, Suspense, useEffect, useRef, useState, type ReactElement } from "react";
import { getProject, getProjectBasicInformation, listProjectLtrs, type Project } from "../api/client";
import { buildProjectIdentityLine } from "../features/projectIdentity";
import { ActionButton, ActionBar } from "../components/common/Actions";
import { hasStepIdentity, isResultsRoute, readStepLink, type StepLink } from "../features/report-workspace/stepLink";
import { readPending } from "../features/report-workspace/pendingChapter";
import { ReportHeader, ReportLayout, reportDestinations } from "../features/report-workspace/ReportLayout";
import { ReportResultsChapter } from "../features/report-workspace/ReportResultsChapter";
import { useReportLeaveGuard } from "../features/report-workspace/useReportLeaveGuard";
import "../workbench.css";
import "../features/report-workspace/reportWorkspaceControls.css";

const ReportWorkspace = lazy(() => import("../features/report-workspace/ReportWorkspace")
  .then(module => ({default:module.ReportWorkspace})));

type ProjectReportWorkspacePageProps = {
  projectId: string;
  entryProject?: Project;
  onBackToWorkbench: () => void;
  onOpenBasicInformation?: () => void;
  returnToHeader?: boolean;
  onHeaderReturned?: () => void;
};

// Opening a step must not mount useLiveReport. Its initial sync and template
// preparation belong to an explicit chapter or document command.
export function ProjectReportWorkspacePage(props: ProjectReportWorkspacePageProps) {
  const {projectId, entryProject, onBackToWorkbench} = props;
  const [target] = useState(() => readStepLink(projectId, location.search));
  const current = useRef(target);
  const [saveSlot, setSaveSlot] = useState<HTMLSpanElement|null>(null);
  const [parked, setParked] = useState(() => readPending(projectId,undefined,-1)?.title);
  useEffect(() => {
    const changed = () => setParked(readPending(projectId,undefined,-1)?.title);
    window.addEventListener('storage',changed);
    return () => window.removeEventListener('storage',changed);
  },[projectId]);
  const [chapter, setChapter] = useState<number | null>(() =>
    !props.returnToHeader && (target || isResultsRoute(location.search)) ? null : -1);
  const [pending, setPending] = useState(false);
  useReportLeaveGuard(pending);
  if (chapter !== null) return <Suspense fallback={<p role="status">Checking project report…</p>}>
    <Authoring {...props} initialChapter={chapter >= 0 ? chapter : undefined}
      step={current.current}/>
  </Suspense>;

  if (!target && hasStepIdentity(location.search)) return <section className="report-workspace-page">
    <ReportHeader identity={entryProject?.project_no || projectId} back={onBackToWorkbench}/>
    <p role="alert">Incomplete or ambiguous step link. Return to Workspace and select the step again.</p>
  </section>;
  const identity = entryProject ? [entryProject.display_project_id || entryProject.project_no,
    entryProject.product_name].filter(Boolean).join(' · ') : projectId;
  function open(number:number) {
    if (!pending) setChapter(number);
  }
  return <section className="report-workspace-page">
    <ReportHeader identity={identity} back={onBackToWorkbench} pending={pending}/>
    <div className="report-live-editor">
      <section className="report-editor" aria-label="Internal report editor">
        <ReportLayout options={reportDestinations} activeId="6" title="Report content" disabled={pending}
          choose={id => { if (id !== '6') open(Number(id)); }}
          tools={<ActionButton type="button" icon="file" size="compact" disabled={pending}
            onClick={() => open(6)}>Report files</ActionButton>}>
          <section className="report-editor-detail" aria-label="6. Test results">
            <div className="report-step-tools">
              <ReportResultsChapter projectId={projectId} step={target} state={null} disabled={false}
                onStepChange={step => { current.current = step; }} onPrepare={() => open(6)}
                reportSave={{slot:saveSlot,blocked:parked ? 'Review unsaved '+parked+' in Report files first.' : undefined}}
                onPendingChange={setPending}/>
            </div>
          </section>
        </ReportLayout>
        <footer className="report-save-bar">
          <ActionBar label="Report changes" className="report-save-controls">
            <span className="c6-save-slot" ref={setSaveSlot}/>
          </ActionBar>
        </footer>
      </section>
    </div>
  </section>;
}

function Authoring({
  projectId, entryProject, initialChapter, step,
  onBackToWorkbench, onOpenBasicInformation, returnToHeader, onHeaderReturned,
}: ProjectReportWorkspacePageProps & {initialChapter?:number; step:StepLink|null}): ReactElement {
  const [identity, setIdentity] = useState<{ projectId: string; label: string } | null>(null);

  useEffect(() => {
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
  }, [projectId, entryProject]);

  return <ReportWorkspace key={projectId} onOpenBasicInformation={onOpenBasicInformation}
    returnToHeader={returnToHeader} onHeaderReturned={onHeaderReturned}
    evidenceStep={step} initialChapter={initialChapter}
    identityLabel={identity?.projectId === projectId ? identity.label : "Connector Project"}
    onBack={onBackToWorkbench}
    projectId={projectId}
  />;
}

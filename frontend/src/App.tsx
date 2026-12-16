import { ActionButton } from "./components/common/Actions";
import {getRuntimeEnvironment, storageNamespace} from "./runtimeEnvironment";
import { LaunchWorksheet, returnPosition } from './features/project-workbench/worksheetNavigation';
import { readStepLink, stepQuery } from './features/report-workspace/stepLink';
import { useReportLeaveGuard } from './features/report-workspace/useReportLeaveGuard';
import { LegacyPlanningBoundary } from './features/tools/LegacyPlanningBoundary';
import { lazy, Suspense, useEffect, useRef, useState, type ComponentProps, type ReactElement } from "react";
import { AppShell } from "./components/layout/AppShell";
import { RouteLoadBoundary } from "./components/layout/RouteLoadBoundary";
import { FrontendDiagnosticsReporter } from "./components/support/FrontendDiagnosticsReporter";
import {
  clearIntakeSession,
  EMPTY_INTAKE_SESSION,
  loadIntakeSession,
  saveIntakeSession,
  type IntakeSessionState
} from "./features/intake/intakeSession";
import { ProjectListPage } from "./pages/ProjectListPage";
const ReferenceLibraryPage = lazy(() => import("./pages/ReferenceLibraryPage").then(module => ({ default: module.ReferenceLibraryPage })));
import { hasTemperatureWorkspace } from "./features/temperature/temperatureWorkspaceStorage";
import "./styles.css";

const IntakeInboxPage = lazy(() =>
  import("./pages/IntakeInboxPage").then((module) => ({ default: module.IntakeInboxPage }))
);
const IntakeCaseReviewPage = lazy(() =>
  import("./pages/IntakeCaseReviewPage").then((module) => ({
    default: module.IntakeCaseReviewPage,
  }))
);
const IntakePackageDetailPage = lazy(() =>
  import("./pages/IntakePackageDetailPage").then((module) => ({
    default: module.IntakePackageDetailPage,
  }))
);
const ProjectMatrixEditorPage = lazy(() =>
  import("./pages/ProjectMatrixEditorPage").then((module) => ({
    default: module.ProjectMatrixEditorPage,
  }))
);
const ProjectFeeEvaluationPage = lazy(() =>
  import("./pages/ProjectFeeEvaluationPage").then((module) => ({
    default: module.ProjectFeeEvaluationPage,
  }))
);
const ProjectBasicInformationPage = lazy(() =>
  import("./pages/ProjectBasicInformationPage").then((module) => ({
    default: module.ProjectBasicInformationPage,
  }))
);
const ResultsWorksheet = lazy(() => import('./features/report-workspace/ResultsWorksheet'));

function WorksheetRoute(props: ComponentProps<typeof ResultsWorksheet>) {
  const [pending, setPending] = useState(false);
  useReportLeaveGuard(pending);
  return <ResultsWorksheet {...props} onPendingChange={setPending} />;
}

const ProjectWorkbenchPage = lazy(() =>
  import("./pages/ProjectWorkbenchPage").then((module) => ({
    default: module.ProjectWorkbenchPage,
  }))
);
type ReportPage = typeof import("./pages/ProjectReportWorkspacePage").ProjectReportWorkspacePage;

// The project check already displayed a loading state. Mount immediately when the
// route chunk arrives, without a second Suspense fallback between check and sync.
function ReportRoute(props: ComponentProps<ReportPage>) {
  const [page, setPage] = useState<{ Page: ReportPage } | { error: unknown }>();
  useEffect(() => {
    let active = true;
    void import("./pages/ProjectReportWorkspacePage").then(
      module => { if (active) setPage({ Page: module.ProjectReportWorkspacePage }); },
      error => { if (active) setPage({ error }); },
    );
    return () => { active = false; };
  }, []);
  if (!page) return <RouteLoadingFallback />;
  if ("error" in page) throw page.error;
  return <page.Page {...props} />;
}

const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((module) => ({ default: module.SettingsPage }))
);
const ToolsPage = lazy(() =>
  import("./pages/ToolsPage").then((module) => ({ default: module.ToolsPage }))
);
const TemperatureRisePage = lazy(() =>
  import("./pages/TemperatureRisePage").then((module) => ({ default: module.TemperatureRisePage }))
);
const LegacyProjectBrowser = lazy(() =>
  import("./features/legacy-projects/LegacyProjectBrowser").then(module => ({ default: module.LegacyProjectBrowser }))
);

const ProjectLibraryMember = lazy(() => import("./features/project-library/ProjectLibraryMember").then(module => ({ default: module.ProjectLibraryMember })));

type Route =
  | { name: "projects" }
  | { name: "intake" }
  | { name: "intakePackage"; packageId: string }
  | { name: "intakeCaseReview"; packageId: string }
  | { name: "projectDetail"; projectId: string }
  | { name: "projectMatrixEditor"; projectId: string }
  | { name: "projectFeeEvaluation"; projectId: string }
  | {
      name: "projectBasicInformation";
      projectId: string;
      initialValuesMode?: "draft" | "authoritative";
      reviewField?: string;
    }
  | { name: "projectReportWorkspace"; projectId: string }
  | { name: "settings" }
  | { name: "tools" }
  | { name: "temperatureRise" }
  | { name: "projectLibraryList" }
  | { name: "reference" }
  | { name: "projectLibraryMember"; memberId: string }
  | { name: "legacyProjectDetail"; recordId: string }
  | { name: "notFound" };

function parseRoute(pathname: string): Route {
  if (pathname === "/reference") return { name: "reference" };
  if (pathname === "/projects" && new URLSearchParams(window.location.search).get("view") === "legacy") return { name: "projectLibraryList" };
  if (pathname === "/" || pathname === "/projects") {
    return { name: "projects" };
  }

  if (pathname === "/intake") {
    return { name: "intake" };
  }

  if (pathname === "/settings") {
    return { name: "settings" };
  }

  if (pathname === "/tools") {
    return { name: "tools" };
  }
  if (pathname === "/tools/temperature-rise") {
    return { name: "temperatureRise" };
  }
  if (["/projects/import", "/tools/project-library", "/projects/import/link", "/tools/legacy-projects"].includes(pathname)) {
    return { name: "reference" };
  }
  if (pathname === "/project-library") return { name: "projectLibraryList" };
  const libraryMemberMatch = pathname.match(/^\/project-library\/([^/]+)$/);
  if (libraryMemberMatch) return { name: "projectLibraryMember", memberId: decodeURIComponent(libraryMemberMatch[1]) };
  const legacyMatch = pathname.match(/^\/legacy-projects\/([^/]+)$/);
  if (legacyMatch) return { name: "legacyProjectDetail", recordId: decodeURIComponent(legacyMatch[1]) };

  const intakePackageMatch = pathname.match(/^\/intake\/([^/]+)$/);
  if (intakePackageMatch) {
    return { name: "intakePackage", packageId: decodeURIComponent(intakePackageMatch[1]) };
  }

  const intakeCaseReviewMatch = pathname.match(/^\/intake\/([^/]+)\/case-review$/);
  if (intakeCaseReviewMatch) {
    return { name: "intakeCaseReview", packageId: decodeURIComponent(intakeCaseReviewMatch[1]) };
  }

  const matrixEditorMatch = pathname.match(/^\/projects\/([^/]+)\/matrix-editor$/);
  if (matrixEditorMatch) {
    return { name: "projectMatrixEditor", projectId: decodeURIComponent(matrixEditorMatch[1]) };
  }

  const feeEvaluationMatch = pathname.match(/^\/projects\/([^/]+)\/fee-evaluation$/);
  if (feeEvaluationMatch) {
    return { name: "projectFeeEvaluation", projectId: decodeURIComponent(feeEvaluationMatch[1]) };
  }

  const basicInformationMatch = pathname.match(/^\/projects\/([^/]+)\/basic-information$/);
  if (basicInformationMatch) {
    return {
      name: "projectBasicInformation",
      projectId: decodeURIComponent(basicInformationMatch[1]),
    };
  }

  const reportWorkspaceMatch = pathname.match(/^\/projects\/([^/]+)\/report-workspace$/);
  if (reportWorkspaceMatch) {
    return {
      name: "projectReportWorkspace",
      projectId: decodeURIComponent(reportWorkspaceMatch[1]),
    };
  }

  const contactMeasurementSetupMatch = pathname.match(
    /^\/projects\/([^/]+)\/contact-measurement-setup$/
  );
  if (contactMeasurementSetupMatch) {
    return {
      name: "projectMatrixEditor",
      projectId: decodeURIComponent(contactMeasurementSetupMatch[1]),
    };
  }

  const match = pathname.match(/^\/projects\/([^/]+)$/);
  if (match) {
    return { name: "projectDetail", projectId: decodeURIComponent(match[1]) };
  }

  return { name: "notFound" };
}

function navigate(path: string, state: Record<string, unknown> = {}): void {
  const destination = parseRoute(new URL(path, window.location.href).pathname);
  const current = parseRoute(window.location.pathname);
  const referenceHasOrigin = destination.name === "reference" && current.name !== "reference";
  window.history.pushState({
    ...state,
    connlabRuntimeScope: storageNamespace("history"),
    referenceHasOrigin,
  }, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

function matrixReturn(projectId:string) {
  const state = history.state;
  const resume = state?.connlabRuntimeScope === storageNamespace("history") && state?.matrixReturn;
  if (resume?.position?.step?.projectId === projectId) return resume;
}

function backToMatrix(projectId: string) {
  const resume = matrixReturn(projectId);
  const path = `/projects/${encodeURIComponent(projectId)}`;
  if (resume) navigate(path + (resume.search || ""), {worksheetOrigin:resume.position});
  else navigate(path);
}

function backFromReference(): void {
  const entry = window.history.state;
  if (entry?.referenceHasOrigin === true && entry.connlabRuntimeScope === storageNamespace("history")) {
    window.history.back();
    return;
  }
  navigate("/projects");
}

function parseCurrentRoute(): Route {
  const route = parseRoute(window.location.pathname);
  if (route.name !== "projectBasicInformation") {
    return route;
  }
  const entryMode = getRuntimeEnvironment() && window.history.state?.connlabRuntimeScope===storageNamespace("history") ? window.history.state?.basicInformationInitialValuesMode : undefined;
  return {
    ...route,
    reviewField: new URLSearchParams(window.location.search).get("review") || undefined,
    initialValuesMode: entryMode === "draft" ? "draft" : "authoritative",
  };
}

// The worksheet shares the report pathname. Dropping its query would mount the
// live editor and synchronize Word as a side effect of returning from the sidebar.
function projectVisit(route: Route) {
  const {pathname, search} = window.location;
  const worksheet = route.name === "projectReportWorkspace" && new URLSearchParams(search).get("worksheet") === "6";
  const resume = worksheet ? {
    matrixReturn: history.state?.connlabRuntimeScope === storageNamespace("history") ? history.state.matrixReturn : undefined,
    connlabWorksheetPosition: history.state?.connlabWorksheetPosition,
  } : undefined;
  return {path: worksheet ? pathname + search : pathname, resume};
}

export default function App(): ReactElement {
  const [route, setRoute] = useState<Route>(parseCurrentRoute);
  const resumeTemperatureWorkspace = useRef<boolean | null>(route.name === "temperatureRise" ? true : null);
  const navigationGeneration = useRef(0);
  const [intakeSession, setIntakeSession] =
    useState<IntakeSessionState>(loadIntakeSession);
  const [lastProjectRoute, setLastProjectRoute] = useState(() => {
    const initialRoute = parseRoute(window.location.pathname);
    return isProjectWorkspaceRoute(initialRoute) ? projectVisit(initialRoute) : null;
  });
  const [intakeInteractionLockReason, setIntakeInteractionLockReason] = useState<string | null>(null);

  useEffect(() => {
    const onPopState = () => {
      navigationGeneration.current += 1;
      const next = parseCurrentRoute();
      if (next.name === "temperatureRise") resumeTemperatureWorkspace.current = true;
      setRoute(next);
    };
    window.addEventListener("popstate", onPopState);
    return () => {
      navigationGeneration.current += 1;
      window.removeEventListener("popstate", onPopState);
    };
  }, []);

  useEffect(() => {
    saveIntakeSession(intakeSession);
  }, [intakeSession]);

  useEffect(() => {
    if (isProjectWorkspaceRoute(route)) {
      setLastProjectRoute(projectVisit(route));
    }
  }, [route]);

  useEffect(() => {
    if (route.name !== "intake" && intakeInteractionLockReason) {
      setIntakeInteractionLockReason(null);
    }
  }, [intakeInteractionLockReason, route.name]);


  function handleShellNavigate(path: string): void {
    const generation = ++navigationGeneration.current;
    if (intakeInteractionLockReason && route.name === "intake") {
      return;
    }
    if (path === "/reference" && route.name === "reference") return;
    if (route.name === "projectReportWorkspace") {
      if (path === "/projects") return;
      // The worksheet updates the current history entry as focus moves without changing the URL.
      setLastProjectRoute(projectVisit(route));
    }
    if (path === "/projects" && route.name !== "projects" && lastProjectRoute) {
      navigate(lastProjectRoute.path, lastProjectRoute.resume);
      return;
    }
    if (path === "/tools") {
      const openTools = (resume: boolean) => {
        if (generation !== navigationGeneration.current) return;
        resumeTemperatureWorkspace.current = resume;
        navigate(resume ? "/tools/temperature-rise" : "/tools");
      };
      if (resumeTemperatureWorkspace.current !== null) openTools(resumeTemperatureWorkspace.current);
      // A fresh app can find the saved draft without loading its source file or table here.
      else void hasTemperatureWorkspace().then(openTools, () => openTools(true));
      return;
    }
    navigate(path);
  }

  function openBasicInformation(projectId: string, reviewField?: string): void {
    const query = reviewField ? `?${new URLSearchParams({ review: reviewField })}` : "";
    navigate(`/projects/${encodeURIComponent(projectId)}/basic-information${query}`);
  }

  const activeRoute =
    route.name === "legacyProjectDetail" || route.name === "projectLibraryList" || route.name === "projectLibraryMember" ? "projects" : route.name === "temperatureRise" ? "tools" : route.name === "projectDetail"
      ? "workbench"
      : route.name === "projectMatrixEditor"
        ? "workbench"
      : route.name === "projectFeeEvaluation"
        ? "workbench"
      : route.name === "projectBasicInformation"
        ? "workbench"
      : route.name === "projectReportWorkspace"
        ? "workbench"
      : route.name === "intakePackage" || route.name === "intakeCaseReview"
        ? "intake"
        : route.name;
  const topBarTitle =
    route.name === "projectLibraryList"
        ? "Projects"
      : route.name === "projectLibraryMember"
        ? "Project Details"
      : route.name === "projectMatrixEditor"
      ? "Matrix Editor"
      : route.name === "projectFeeEvaluation"
        ? "Fee Evaluation"
      : route.name === "projectBasicInformation"
        ? "Basic Information"
      : route.name === "projectReportWorkspace"
        ? "Report"
      : route.name === "temperatureRise"
        ? "Temperature Rise"
      : route.name === "legacyProjectDetail"
        ? "Project Files"
        : undefined;

  const projectParams = new URLSearchParams(window.location.search);
  const importBatchId = projectParams.get("batch") ?? "";
  const batchSuffix = importBatchId ? `?batch=${encodeURIComponent(importBatchId)}` : "";
  const projectsPath = `/projects${batchSuffix}`;
  const returnProjectId = new URLSearchParams(window.location.search).get("project");
  const fromReference = new URLSearchParams(window.location.search).get("from") === "reference";
  const projectFolderId = route.name !== "projectDetail" && isProjectWorkspaceRoute(route) && "projectId" in route ? route.projectId : undefined;

  return (
    <>
      <FrontendDiagnosticsReporter />
      <AppShell
      activeRoute={activeRoute}
      projectFolderId={projectFolderId}
      interactionLocked={Boolean(intakeInteractionLockReason)}
      interactionLockedReason={intakeInteractionLockReason ?? undefined}
      topBarTitle={topBarTitle}
      topBarActions={route.name === "reference" ? (
        <ActionButton icon="arrow-left" onClick={backFromReference}>
          Back
        </ActionButton>
      ) : undefined}
      onNavigate={handleShellNavigate}
    >
      <RouteLoadBoundary key={JSON.stringify(route)}>
      <Suspense fallback={<RouteLoadingFallback />}>
      {route.name === "reference" && <ReferenceLibraryPage onOpenSettings={() => navigate("/settings")} />}
      {(route.name === "projects" || route.name === "projectLibraryList") && (
        <>
          <ProjectListPage
            onOpenProject={(id) => navigate(`/projects/${encodeURIComponent(id)}${batchSuffix}`)}
            batchId={importBatchId}
            onViewAll={() => navigate('/projects')}
            onOpenMember={id => navigate(`/reference?entry=${encodeURIComponent(`member:${id}`)}`)}
            onOpenLinked={id => navigate(`/reference?entry=${encodeURIComponent(`linked:${id}`)}`)}
            onImport={() => navigate("/reference")}
          />
        </>
      )}
      {route.name === "intake" && (
        <IntakeInboxPage
          session={intakeSession}
          onExit={() => {
            clearIntakeSession();
            setIntakeSession(EMPTY_INTAKE_SESSION);
            navigate("/projects");
          }}
          onProjectCreated={(projectId) => {
            clearIntakeSession();
            setIntakeSession(EMPTY_INTAKE_SESSION);
            navigate(`/projects/${encodeURIComponent(projectId)}`);
          }}
          onInteractionLockChange={setIntakeInteractionLockReason}
          onSessionChange={setIntakeSession}
        />
      )}
      {route.name === "intakePackage" && (
        <IntakePackageDetailPage
          packageId={route.packageId}
          onBack={() => navigate("/intake")}
          onOpenCaseReview={() => navigate(`/intake/${encodeURIComponent(route.packageId)}/case-review`)}
        />
      )}
      {route.name === "intakeCaseReview" && (
        <IntakeCaseReviewPage
          initialCaseId={intakeSession.selectedPrecheckCaseId}
          packageId={route.packageId}
          onExit={() => {
            clearIntakeSession();
            setIntakeSession(EMPTY_INTAKE_SESSION);
            navigate("/projects");
          }}
          onProjectConfirmed={() => {
            clearIntakeSession();
            setIntakeSession(EMPTY_INTAKE_SESSION);
          }}
        />
      )}
      {isProjectWorkspaceRoute(route) && 'projectId' in route ? <LegacyPlanningBoundary key={route.projectId} projectId={route.projectId}
        onTools={()=>navigate('/tools?planning=matrix')} onIntake={()=>navigate('/intake')}
        renderProject={route.name === "projectReportWorkspace" ? entryProject => projectParams.get('worksheet') === '6' ? (
          <WorksheetRoute key={route.projectId + window.location.search} project={entryProject}
            target={readStepLink(route.projectId, window.location.search)}
            back={() => {
              const origin = window.history.state;
              if (origin?.fromMatrix === route.projectId && origin.connlabRuntimeScope === storageNamespace('history')) {
                window.history.back();
              } else {
                backToMatrix(route.projectId);
              }
            }}
            openReport={step => navigate(`/projects/${encodeURIComponent(route.projectId)}/report-workspace` +
              (step ? '?' + stepQuery(step) : ''), {matrixReturn:matrixReturn(route.projectId)})} />
        ) : (
          <ReportRoute entryProject={entryProject}
            onOpenBasicInformation={() => {
              window.history.replaceState({
                ...window.history.state,reportHeaderReturn:route.projectId,connlabRuntimeScope:storageNamespace("history"),
              },"",window.location.href);
              navigate(`/projects/${encodeURIComponent(route.projectId)}/basic-information`, {reportOrigin: route.projectId, matrixReturn:matrixReturn(route.projectId)});
            }}
            returnToHeader={window.history.state?.reportHeaderReturn === route.projectId && window.history.state?.connlabRuntimeScope === storageNamespace("history")}
            onHeaderReturned={() => {
              const {reportHeaderReturn: _, ...historyState} = window.history.state || {};
              window.history.replaceState(historyState,"",window.location.href);
            }}
            projectId={route.projectId}
            onBackToWorkbench={() => backToMatrix(route.projectId)}
          />
        ) : route.name === "projectDetail" ? entryProject => (
        <LaunchWorksheet.Provider value={(step,destination) => {
          const query = stepQuery(step);
          if (destination !== 'report') query.set('worksheet', '6');
          navigate(`/projects/${encodeURIComponent(route.projectId)}/report-workspace?${query}`, {
            fromMatrix:destination === "report" ? undefined : route.projectId,
            matrixReturn:{search:window.location.search, position:returnPosition(route.projectId)},
          });
        }}>
        <ProjectWorkbenchPage
          entryProject={entryProject}
          projectId={route.projectId}
          onBack={() => {
            setLastProjectRoute(null);
            navigate(projectsPath);
          }}
          onOpenMatrixEditor={() =>
            navigate(`/projects/${encodeURIComponent(route.projectId)}/matrix-editor`)
          }
          onOpenFeeEvaluation={() =>
            navigate(`/projects/${encodeURIComponent(route.projectId)}/fee-evaluation`)
          }
          onOpenBasicInformation={(field) =>
            openBasicInformation(route.projectId, field)
          }
          onOpenReportWorkspace={() =>
            navigate(`/projects/${encodeURIComponent(route.projectId)}/report-workspace`)
          }
          onOpenSettings={() => navigate("/settings")}
          onBrowseProjectFiles={() => navigate(`/reference?entry=${encodeURIComponent(`project:${route.projectId}`)}`)}
        />
        </LaunchWorksheet.Provider>
        ) : undefined}>
      {route.name === "projectMatrixEditor" && (
        <ProjectMatrixEditorPage
          projectId={route.projectId}
          onBackToWorkbench={() => navigate(`/projects/${encodeURIComponent(route.projectId)}`)}
        />
      )}
      {route.name === "projectFeeEvaluation" && (
        <ProjectFeeEvaluationPage
          projectId={route.projectId}
          onBackToWorkbench={() => navigate(`/projects/${encodeURIComponent(route.projectId)}`)}
        />
      )}
      {route.name === "projectBasicInformation" && (
        <ProjectBasicInformationPage
          projectId={route.projectId}
          initialValuesMode={route.initialValuesMode ?? "authoritative"}
          reviewField={route.reviewField}
          onDraftSaved={() => {
            const current = parseRoute(window.location.pathname);
            if (current.name !== "projectBasicInformation" || current.projectId !== route.projectId) {
              return;
            }
            // Only a successful autosave marks this history entry as refresh-recoverable.
            window.history.replaceState(
              { ...window.history.state, basicInformationInitialValuesMode: "draft", connlabRuntimeScope:storageNamespace("history") },
              "",
              window.location.href
            );
          }}
          onBackToWorkbench={() => {
            const fromReport = window.history.state?.reportOrigin === route.projectId && window.history.state?.connlabRuntimeScope === storageNamespace("history");
            navigate(`/projects/${encodeURIComponent(route.projectId)}${fromReport ? "/report-workspace" : ""}`,
              fromReport ? {reportHeaderReturn:route.projectId, matrixReturn:matrixReturn(route.projectId)} : {});
          }}
        />
      )}
      </LegacyPlanningBoundary> : null}
      {route.name === "settings" && <SettingsPage />}
      {route.name === "tools" && <ToolsPage onOpenTemperatureRise={() => navigate('/tools/temperature-rise')} />}
      {route.name === "projectLibraryMember" && <ProjectLibraryMember backLabel={fromReference ? "Back to Library" : returnProjectId ? "Back to Project" : "Back to Projects"} memberId={route.memberId} onBack={() => navigate(fromReference ? "/reference" : returnProjectId ? `/projects/${encodeURIComponent(returnProjectId)}` : projectsPath)} onOpenProject={(id, destination) => navigate(`/projects/${encodeURIComponent(id)}${destination === 'matrix' ? '/matrix-editor' : destination === 'report' ? '/report-workspace' : ''}`)} />}
      {route.name === "legacyProjectDetail" && <LegacyProjectBrowser backLabel={fromReference ? "Back to Library" : "Back to Projects"} recordId={route.recordId} onBack={() => navigate(fromReference ? "/reference" : projectsPath)} />}
      {route.name === "temperatureRise" && <TemperatureRisePage onBack={() => {
        // Called only after the confirmed workspace deletion has committed successfully.
        resumeTemperatureWorkspace.current = false;
        navigate('/tools');
      }} />}
      {route.name === "notFound" && (
        <section className="panel">
          <h2>Page not found</h2>
          <button type="button" onClick={() => navigate("/projects")}>
            Back to projects
          </button>
        </section>
      )}
      </Suspense>
      </RouteLoadBoundary>
      </AppShell>
    </>
  );
}

function RouteLoadingFallback(): ReactElement {
  return (
    <section className="panel" role="status">
      Loading workspace...
    </section>
  );
}

function isProjectWorkspaceRoute(route: Route): boolean {
  return (
    route.name === "projectDetail" ||
    route.name === "projectMatrixEditor" ||
    route.name === "projectFeeEvaluation" ||
    route.name === "projectBasicInformation" ||
    route.name === "projectReportWorkspace"
  );
}

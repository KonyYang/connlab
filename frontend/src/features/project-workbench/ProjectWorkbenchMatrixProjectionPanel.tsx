import {memo, useCallback, useContext, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState} from "react";
import type {TestGroup} from "../../api/client";
import type {StepLink} from "../report-workspace/stepLink";
import {ActionBar, ActionButton, SearchField} from "../../components/common/Actions";
import {UiIcon} from "../../components/common/UiIcon";
import {CaptureMatrixView, LaunchWorksheet, rememberPosition, restorePosition, returnPosition, revealMatch} from "./worksheetNavigation";
import {buildMatrixProjectionViewModel, type MatrixProjectionTokenCell} from "./projectWorkbenchMatrixProjectionSelectors";
import {buildProgress, defaultView, displayStepMarker, markerLabels, groupLabel as groupStatusLabel, groupProgress, groupStepTooltips,
  executionSummary, reviewCount, filters, matchesProgress, hasCurrentFailure, hasMissingRecords, type Filter, type MatrixView} from "./matrixProgress";
import {GroupDetails,GroupStatus} from "./GroupStatus";
import {MatrixStep,StepSymbol} from "./MatrixStep";
import "../report-workspace/worksheetProgress.css";
import {useGroupEditGuard} from "./groupEditGuard";
import {useOverviewReads, type OverviewSource} from "./overviewReads";

function countLabel(count:number, name:string) {
  return `${count} ${name}${count === 1 ? "" : "s"}`;
}

type Props = OverviewSource & {onTokenSelect?: (token: MatrixProjectionTokenCell | null) => void};

export const ProjectWorkbenchMatrixProjectionPanel = memo(function ProjectWorkbenchMatrixProjectionPanel(props:Props) {
  return <MatrixProjection key={JSON.stringify([props.projectId,props.preview?.confirmed_matrix_id])} {...props}/>;
});

function MatrixProjection(props:Props) {
  const reads = useOverviewReads(props);
  const plan = useMemo(() => reads.preview?.preview_status === "ready"
    ? buildMatrixProjectionViewModel(reads.preview) : null,[reads.preview]);
  const origin = useMemo(() => returnPosition(props.projectId),[props.projectId]);
  const target = useMemo(() => {
    if (!origin?.step || !plan) return;
    const {step} = origin;
    const matches = plan.rows.flatMap(row => Object.values(row.cellsByGroupKey).flat())
      .filter(({evidenceStep:link}) => link && link.matrix === step.matrix && link.group === step.group
        && link.row === step.row && link.token === step.token);
    if (matches.length === 1) return matches[0];
  },[plan,origin]);

  const {state} = reads;
  if (state === "not_ready") return <p>No active confirmed matrix yet. Confirm Matrix authority first.</p>;
  if (state === "error") return <p role="alert" className="error">Unable to load Matrix projection. Try again after confirming Matrix authority.</p>;
  if (state === "loading") return <section aria-busy="true" aria-label="Matrix Projection"/>;
  return <Overview {...props} reads={reads} plan={plan} origin={origin} target={target}/>;
}

type OverviewProps = Props & {
  reads: ReturnType<typeof useOverviewReads>;
  plan: ReturnType<typeof buildMatrixProjectionViewModel> | null;
  origin: ReturnType<typeof returnPosition>;
  target?: MatrixProjectionTokenCell;
};

function Overview({projectId,reads,plan,origin,target,onTokenSelect}:OverviewProps) {
  const {completionError,loadingGroups} = reads;
  // Keep filter membership and the exact retest link during a recheck.
  // RetestTarget checks that link against the live round at the destination.
  // Only the neutral projection may be displayed until the read finishes.
  const snapshot = completionError ? null : reads.completion;
  const navigation = useMemo(() => plan && buildProgress(plan,snapshot),[plan,snapshot]);
  const completion = loadingGroups ? null : snapshot;
  const progress = useMemo(() => loadingGroups && plan && snapshot ? buildProgress(plan,null) : navigation,
    [loadingGroups,plan,snapshot,navigation]);
  const groupHints=useMemo(()=>groupStepTooltips(progress?.steps.values() ?? []),[progress]);
  const launch = useContext(LaunchWorksheet);
  const [selected,select] = useState(target);
  const sameVisit=!!target || !!(origin?.matrix && origin.matrix===plan?.confirmedMatrixId);
  const [view,setView] = useState<MatrixView>(() => sameVisit && origin?.view && Object.hasOwn(filters,origin.view.filter)
    && typeof origin.view.search === "string" ? origin.view : defaultView);
  const [pinned,setPinned] = useState(!!target);
  const [blocked,setBlocked] = useState("");
  const [detail,setDetail]=useState<{item:TestGroup; button:HTMLButtonElement}>();
  const dirty=useRef(false);
  const saving = useRef(false);
  const restoring = useRef(sameVisit);
  const table = useRef<HTMLTableElement>(null);
  const capture=useContext(CaptureMatrixView);
  useImperativeHandle(capture,()=>()=>{
    if (plan && table.current) rememberPosition({projectId,matrix:plan.confirmedMatrixId},table.current,view);
  },[projectId,plan,view]);
  useEffect(() => {onTokenSelect?.(null);},[onTokenSelect]);
  useEffect(() => { if (selected) onTokenSelect?.(selected); },[selected,onTokenSelect]);

  // A new Chapter 6 record may no longer match the originating filter. Keep
  // the exact step visible until the user changes their own view.
  const visible = useMemo(() => {
    const matches = new Set<MatrixProjectionTokenCell>();
    for (const step of navigation?.steps.values() ?? []) if (matchesProgress(step,view)) matches.add(step.cell);
    return matches;
  },[navigation,view]);
  const outside = pinned && target && !visible.has(target);
  const waiting = view.filter!=="all" && loadingGroups;
  useLayoutEffect(() => {
    if (!restoring.current || !origin || waiting) return;
    const anchor = origin.step ? table.current?.querySelector<HTMLButtonElement>("button.is-selected") : table.current;
    if (anchor) return restorePosition(origin,anchor);
  },[origin,waiting,loadingGroups]);

  const intent = useRef<{cell:MatrixProjectionTokenCell; button:HTMLButtonElement; panel?:"details"|"review"} | null>(null);
  const stopRestore = () => { restoring.current = false; intent.current=null; };
  const guard = useCallback(() => {
    if (!saving.current && !dirty.current) return false;
    setBlocked(saving.current ? "Wait for the group update before leaving the Workbench."
      : "Save or discard the group changes before leaving the Workbench.");
    return true;
  },[]);
  useGroupEditGuard(guard);

  const activate = useCallback((cell:MatrixProjectionTokenCell,button:HTMLButtonElement,panel?:"details"|"review") => {
    stopRestore();
    select(cell);
    const step = cell.evidenceStep;
    if (!launch) return;
    const destination = navigation?.steps.get(cell);
    if (!step || step.projectId !== projectId || !destination?.unique) {
      setBlocked("Cannot uniquely locate this step. Check the confirmed Matrix.");
      return;
    }
    if (guard()) return;
    const facts=destination.facts;
    // A physical step alone cannot identify an outstanding retest. Use the
    // read already in flight, retaining a known explicit round for destination checks.
    if (!facts?.retest_id && (loadingGroups || completionError)) {
      intent.current={cell,button,panel};
      if (!loadingGroups) reads.refreshGroups.current();
      return;
    }
    rememberPosition({step},button,view);
    // Resolve the shortcut after any pending progress read, using the same facts as the marker.
    const needsReview=matchesProgress(destination,{search:"",filter:"attention"});
    const defaultPanel=needsReview ? "details" : undefined;
    const destinationPanel=panel ?? (hasMissingRecords(destination) ? "sources" : defaultPanel);
    const review=facts && (facts.retest_id || destinationPanel && (facts.review_required || facts.evidence_review_required ||
      facts.reported_fail || facts.previous_fail || facts.verified_fail || facts.retest_review));
    const target:StepLink = destinationPanel && destinationPanel!=="review" ? {...step,panel:destinationPanel} : step;
    launch(review ? {...target,basis:true,...(facts.retest_id?{retest:facts.retest_id}:{})} : target);
  },[guard,launch,navigation,projectId,view,loadingGroups,completionError,reads.refreshGroups]);

  useLayoutEffect(()=>{
    if (loadingGroups) {
      const cancel=()=>{intent.current=null;};
      window.addEventListener("blur",cancel);
      return ()=>window.removeEventListener("blur",cancel);
    }
    const request=intent.current;
    intent.current=null;
    if (!request || completionError || !request.button.isConnected || document.activeElement!==request.button) return;
    if (!navigation?.steps.get(request.cell)?.facts) {
      setBlocked("Cannot verify this step. Refresh the project to check Test Status.");
      return;
    }
    activate(request.cell,request.button,request.panel);
  },[loadingGroups,completionError,navigation,activate]);

  function renderCompletion(item:TestGroup) {
    return <GroupStatus item={item} open={button=>setDetail({item,button})}/>;
  }

  const other = completion?.groups.filter(item => !plan?.groupColumns.some(group => item.group_key === group.groupKey));
  useLayoutEffect(() => {
    if (restoring.current || !view.search && view.filter === "all") return;
    if (table.current) revealMatch(table.current);
  },[view,waiting]);

  const setFilter = (next:MatrixView) => {
    stopRestore();
    setPinned(false);
    setView(next);
    const wrap = table.current?.parentElement;
    if (wrap) wrap.scrollTop = wrap.scrollLeft = 0;
  };
  const steps = Array.from(progress?.steps.values() ?? []);
  const loadingStatus = loadingGroups && !completionError;
  const markers = new Set(steps.map(step=>displayStepMarker(step,loadingStatus)));
  const summary=completion?.summary;
  const hasMissing=steps.some(hasMissingRecords);
  // The Pending and Needs review totals include every group, regardless of the current filter.
  const unverifiedPass=steps.some(step=>!step.facts?.verified_pass &&
    ["pass","acceptable"].includes(displayStepMarker(step,loadingStatus)));
  const pending=steps.filter(step=>matchesProgress(step,{search:"",filter:"pending"})).length;
  const filterLabels=summary?.finished==null ? filters : {...filters,tested:"Done",not_tested:"Not started"};
  const written = steps.filter(step => step.written).length;
  const signed = steps.filter(step => matchesProgress(step,{search:"",filter:"signed"})).length;
  const reviewSteps = new Set(steps.filter(step => matchesProgress(step,{search:"",filter:"attention"})));
  const attention = reviewSteps.size;
  const draftCount = steps.filter(step => matchesProgress(step,{search:"",filter:"draft"})).length;
  const detailGroup=detail && (navigation?.groups.get(detail.item.group_key) ?? detail.item);
  const jump=()=>{
    const row=table.current?.querySelector<HTMLElement>(".wb-group-status");
    row?.focus({preventScroll:true});
    row?.scrollIntoView({block:"nearest",inline:"nearest"});
  };
  const active = view.search.trim() || view.filter !== "all";
  const columnCount = plan?.groupColumns.length ?? 0;
  return <section className="runtime-console-matrix-projection wb-progress" aria-label="Matrix Projection"
    onPointerDownCapture={stopRestore} onWheelCapture={stopRestore}
    onKeyDownCapture={event=>{if (!event.repeat) stopRestore();}}
    onBlurCapture={event=>{if (!intent.current || event.target===intent.current.button) stopRestore();}}
    onChangeCapture={() => setBlocked("")}>
    {detail && detailGroup && <GroupDetails item={detailGroup} project={projectId} reads={reads}
      dirty={dirty} saving={saving} close={()=>setDetail(undefined)}
      steps={steps.filter(step=>step.cell.groupKey===detailGroup.group_key).sort((a,b)=>a.cell.sequence-b.cell.sequence)}
      open={step=>{setDetail(undefined);activate(step.cell,detail.button,"review");}}/>}
    {blocked && <p role="alert" className="error">{blocked}</p>}
    {!detail && completionError && <p role="alert" className="error">{completionError}</p>}
    {origin?.step && !target && <p role="status">The previous step is no longer unique in this Matrix. Choose a current step.</p>}
    {other?.length ? <div aria-label="Other groups" className="wb-other-groups">
      {other.map(item => <div key={item.group_key}>{item.group_label}: {renderCompletion(item)}</div>)}
    </div> : null}
    {!plan || !progress ? <p>Active confirmed matrix found, but no previewable Matrix tokens are available.</p> : <>
      <ActionBar className="wb-progress-bar" label="Matrix progress">
        <strong><UiIcon name="grid"/>{active ? `${visible.size}/` : ""}{countLabel(plan.totalTokenCount,"step")}</strong>
        {summary && completion ? <>
          <span className="wb-tested" aria-live="polite">{executionSummary(summary,completion.total_count)}
            {pending>0 && " · "+(summary.finished==null ? countLabel(pending,"decision") : pending)+" pending"}</span>
          {summary.finished!=null && !!summary.applicable && <span>{summary.verified_pass} {unverifiedPass?"verified":"passed"}</span>}
          <button type="button" className="wb-jump-groups" title="Go to Test Status" onClick={jump}>
            <span>{completion.total_count?`${completion.completed_count}/${countLabel(completion.total_count,"group")} completed`:"No applicable groups"}
              {!!summary.historical && " · "+summary.historical+" historical"}</span><UiIcon name="arrow-down"/>
          </button>
          {!!summary.na_groups && <span>{summary.na_groups} N/A {summary.na_groups===1?"group":"groups"}</span>}
          {completion.management_review && <button type="button" className="wb-issue wb-reported" onClick={jump}>
            Review earlier scope in Test Status</button>}
          {!!summary.verified_fail && <button type="button" className="wb-issue wb-failed"
            onClick={()=>setFilter({search:"",filter:"fail"})}>× {summary.verified_fail} failed</button>}
          {!!summary.reported_fail && <button type="button" className="wb-issue wb-reported"
            onClick={()=>setFilter({search:"",filter:"reported"})}>{summary.reported_fail} reported</button>}
          {attention>0 && <><span className="wb-review-scope">All groups</span><ActionButton icon="bell" size="compact" variant="quiet" className="wb-review"
            onClick={()=>setFilter({search:"",filter:view.filter==="attention"?"all":"attention"})}
            aria-pressed={view.filter==="attention"}>{countLabel(attention,"step")} to review</ActionButton></>}
          {completion.estimated_completion_date && <span>Est. {completion.estimated_completion_date}</span>}
        </>:<span>{loadingGroups?"Progress · …":"Progress unavailable"}</span>}
        <details className="wb-chapter-progress">
          <summary>Details</summary>
          <span>Ch. 6{completion ? ` · ${countLabel(signed,"decision")} · ${countLabel(draftCount,"draft")}` : loadingGroups?" · …":" · Unknown"}</span>
          {completion && !completion.word_unverified && <span>{written} saved in report</span>}
          {summary && <span>{[summary.unknown && summary.unknown+" unknown",summary.not_applicable && summary.not_applicable+" N/A",
            summary.incomplete && summary.incomplete+" incomplete",summary.conflict && countLabel(summary.conflict,"conflict"),
            summary.finished==null && summary.verified_pass && summary.verified_pass+" passed",reviewCount(summary,attention)
          ].filter(Boolean).join(" · ")}</span>}
        </details>
        <div className="wb-step-filters">
          <SearchField label="Search Matrix" placeholder="Test, group, step…" value={view.search}
            onChange={event => setFilter({...view,search:event.target.value})}/>
          <select className="cl-select" aria-label="Filter steps" value={view.filter}
            onChange={event => setFilter({...view,filter:event.target.value as Filter})}>
            {Object.entries(filterLabels).filter(([key])=>key!=="missing" || hasMissing || view.filter==="missing").map(([key,label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </div>
      </ActionBar>
      {outside && !waiting && <span role="status">Returned step is outside the filter. Change the filter to hide it.</span>}
      <div className="runtime-console-matrix-projection-table-wrap" role="region" aria-label="Matrix steps" tabIndex={0}>
        <table className="runtime-console-matrix-projection-table" ref={table}
          style={{minWidth:`calc(var(--wb-test) + ${columnCount} * var(--wb-group))`}}>
          <colgroup><col className="wb-test"/>{plan.groupColumns.map(group => <col key={group.groupKey}/>)}</colgroup>
          <thead><tr>
            <th>Test item</th>
            {plan.groupColumns.map(({groupKey,groupLabel}) => {
              const group = progress.groups.get(groupKey);
              const failed=group && hasCurrentFailure(group);
              const description=group && groupStatusLabel(group)+(failed?" · Fail":"");
              const title="Open Test Status for "+(/^group\b/i.test(groupLabel)?groupLabel:"Group "+groupLabel);
              const hint=groupHints.get(groupKey);
              return <th key={groupKey} scope="col" aria-label={groupLabel}>
                {group?.group_id && group.status!=="check_matrix" ?
                  <button type="button" className="wb-group-trigger" aria-haspopup="dialog" title={hint}
                    data-progress={groupProgress(group)} data-current-fail={failed || undefined}
                    aria-label={title} aria-description={[description,hint].filter(Boolean).join("\n")}
                    onClick={event=>setDetail({item:group,button:event.currentTarget})}>{groupLabel}</button>:groupLabel}
              </th>;
            })}
          </tr></thead>
          <tbody>
            {plan.rows.map(row => {
              const columns = plan.groupColumns.map(group => (row.cellsByGroupKey[group.groupKey] ?? [])
                .filter(cell => visible.has(cell) || (cell === target && pinned)));
              if (!columns.some(column => column.length)) return null;
              return <tr key={row.rowKey}>
                <th scope="row">{row.testItem}</th>
                {columns.map((cells,column) => <td key={plan.groupColumns[column].groupKey}>
                  {cells.length > 0 && <div className="runtime-console-matrix-token-stack">
                    {cells.map((cell,index) => {
                      const step = progress.steps.get(cell)!;
                      const key = cell.tokenReference + ":" + index;
                      return <span key={key} data-worksheet-outcome="">
                        <MatrixStep step={step} loading={loadingStatus} selected={selected === cell}
                          needsReview={reviewSteps.has(step)} activate={activate} restoring={restoring}/>
                      </span>;
                    })}
                  </div>}
                </td>)}
              </tr>;
            })}
            {!visible.size && !outside && <tr><td colSpan={columnCount+1}>
              {waiting ? "Checking progress…" : <ActionButton variant="quiet" size="compact" icon="undo"
                onClick={() => setFilter(defaultView)}>No matches · Clear filters</ActionButton>}
            </td></tr>}
            <tr className="runtime-console-matrix-meta-row">
              <th scope="row">Sample sizes</th>
              {plan.groupColumns.map(group => <td key={group.groupKey}>{group.sampleQuantityExpression || "—"}</td>)}
            </tr>
            <tr className="runtime-console-matrix-meta-row wb-group-status" tabIndex={-1}>
              <th scope="row">Test Status</th>
              {plan.groupColumns.map(({groupKey}) => {
                const item = progress.groups.get(groupKey);
                return <td key={groupKey}>{item ? renderCompletion(item) : loadingGroups
                  ? <div className="wb-status" aria-busy="true">…</div>
                  : "Unavailable"}</td>;
              })}
            </tr>
          </tbody>
        </table>
      </div>
      <div className="wb-key">
        {markers.size>0 && <details>
          <summary>Step status</summary>
          <div>{Array.from(markers,mark=>mark==="review" || mark==="conflict" && attention>0 ? null :
            <span key={mark} data-marker={mark}><StepSymbol marker={mark}/> {markerLabels[mark][1]}</span>)}
            {attention>0 && <span className="wb-step-review"><UiIcon name="bell"/> Review required</span>}
          </div>
        </details>}
        <span>F2 · Details in Chapter 6</span>
      </div>
    </>}
  </section>;
}

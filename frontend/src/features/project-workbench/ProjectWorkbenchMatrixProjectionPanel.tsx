import {memo, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactElement} from "react";
import {updateGroupCompletion, type GroupCompletion, type GroupCompletionUpdate} from "../../api/client";
import {ActionBar, ActionButton, IconButton, SearchField} from "../../components/common/Actions";
import {UiIcon} from "../../components/common/UiIcon";
import {LaunchWorksheet, rememberPosition, restorePosition, returnPosition} from "./worksheetNavigation";
import {buildMatrixProjectionViewModel, type MatrixProjectionTokenCell} from "./projectWorkbenchMatrixProjectionSelectors";
import {buildProgress, defaultView, executionLabels, executionMarks, filters, matchesProgress, reports, type Filter, type MatrixView} from "./matrixProgress";
import {MatrixStep} from "./MatrixStep";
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
    if (!origin || !plan) return;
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
  const {completion,setCompletion,completionError,setCompletionError,loadingGroups,canEdit,drafts,unavailable} = reads;
  const {tested} = reads;
  const progress = useMemo(() => plan && buildProgress(plan,completion,drafts,tested),[plan,completion,drafts,tested]);
  const launch = useContext(LaunchWorksheet);
  const [selected,select] = useState(() => target ?? Object.values(plan?.rows[0]?.cellsByGroupKey ?? {})[0]?.[0]);
  const [view,setView] = useState<MatrixView>(() => target && origin?.view && Object.hasOwn(filters,origin.view.filter)
    && typeof origin.view.search === "string" ? origin.view : defaultView);
  const [pinned,setPinned] = useState(!!target);
  const [blocked,setBlocked] = useState("");
  const [busy,setBusy] = useState(false);
  const dirtyGroups = useRef(new Set<string>());
  const saving = useRef(false);
  const restoring = useRef(!!target);
  const table = useRef<HTMLTableElement>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    onTokenSelect?.(null);
    return () => { alive.current = false; };
  },[onTokenSelect]);
  useEffect(() => { if (selected) onTokenSelect?.(selected); },[selected,onTokenSelect]);

  // A new Chapter 6 record may no longer match the originating filter. Keep
  // the exact step visible until the user changes their own view.
  const visible = useMemo(() => {
    const matches = new Set<MatrixProjectionTokenCell>();
    for (const step of progress?.steps.values() ?? []) if (matchesProgress(step,view)) matches.add(step.cell);
    return matches;
  },[progress,view]);
  const outside = pinned && target && !visible.has(target);
  const byExecution = ["tested","not_tested","execution_unknown"].includes(view.filter);
  const waiting = byExecution ? tested === undefined : view.filter === "open" ? loadingGroups :
    view.filter !== "all" && ((!drafts && !unavailable) || (view.filter === "attention" && (loadingGroups || tested === undefined)));
  useLayoutEffect(() => {
    if (!restoring.current || !origin || waiting) return;
    const button = table.current?.querySelector<HTMLButtonElement>("button.is-selected");
    if (button) return restorePosition(origin,button);
  },[origin,waiting,loadingGroups,drafts,unavailable]);

  const stopRestore = () => { restoring.current = false; };
  const guard = useCallback(() => {
    if (!saving.current && !dirtyGroups.current.size) return false;
    setBlocked(saving.current ? "Wait for the group update before leaving the Workbench."
      : "Save or revert the edited group description before leaving the Workbench.");
    return true;
  },[]);
  useGroupEditGuard(guard);

  const activate = useCallback((cell:MatrixProjectionTokenCell,button:HTMLButtonElement) => {
    stopRestore();
    select(cell);
    const step = cell.evidenceStep;
    if (!launch) return;
    if (!step || step.projectId !== projectId || !progress?.steps.get(cell)?.unique) {
      setBlocked("Cannot uniquely locate this step. Check the confirmed Matrix.");
      return;
    }
    if (guard()) return;
    rememberPosition(step,button,view);
    launch(step);
  },[guard,launch,progress,projectId,view]);

  function renderCompletion(item:GroupCompletion["groups"][number]) {
    return <GroupCompletionControl key={item.group_key} dirtyGroups={dirtyGroups.current} item={item}
      busy={busy} disabled={!canEdit || busy} onSave={changes => {
        if (!completion || !canEdit || saving.current) return;
        saving.current = true;
        setBlocked(""); setBusy(true); setCompletionError(null);
        void updateGroupCompletion(projectId,item.group_key,completion.confirmed_matrix_id,changes).then(value => {
          if (!alive.current) return;
          if (value.confirmed_matrix_id !== completion.confirmed_matrix_id) {
            setCompletionError("Matrix changed. Refresh the project before saving again.");
            return;
          }
          setCompletion(value);
        }).catch(() => {
          if (alive.current) setCompletionError("Unable to update group completion. Refresh the project and try again.");
        }).finally(() => {
          saving.current = false;
          if (alive.current) { setBusy(false); setBlocked(""); }
        });
      }}/>;
  }

  const other = completion?.groups.filter(item => !plan?.groupColumns.some(group => item.group_key === group.groupKey));
  useLayoutEffect(() => {
    if (restoring.current || !view.search && view.filter === "all") return;
    const wrap = table.current?.parentElement;
    const first = table.current?.querySelector("button.runtime-console-matrix-token");
    if (!wrap || !first) return;
    const box = wrap.getBoundingClientRect(), cell = first.getBoundingClientRect();
    if (cell.right > box.right) wrap.scrollLeft += cell.right - box.right + 32;
  },[view,waiting]);

  const setFilter = (next:MatrixView) => {
    setPinned(false);
    setView(next);
    const wrap = table.current?.parentElement;
    if (wrap) wrap.scrollTop = wrap.scrollLeft = 0;
  };
  const steps = Array.from(progress?.steps.values() ?? []);
  const statuses = new Set(steps.map(step => step.report));
  const executions = new Set(steps.map(step => step.execution));
  const testedCount = steps.filter(step => step.execution === "tested").length;
  const conflicts = steps.filter(step => step.executionConflict).length;
  const unknown = steps.filter(step => step.execution === "unknown").length;
  const written = steps.filter(step => step.written).length;
  const signed = steps.filter(step => matchesProgress(step,{search:"",filter:"signed"})).length;
  const attention = steps.filter(step => matchesProgress(step,{search:"",filter:"attention"})).length;
  const draftCount = steps.filter(step => matchesProgress(step,{search:"",filter:"draft"})).length;
  const completed = completion?.groups.filter(group => group.completed && !group.needs_review).length;
  const active = view.search.trim() || view.filter !== "all";
  const columnCount = plan?.groupColumns.length ?? 0;
  return <section className="runtime-console-matrix-projection wb-progress" aria-label="Matrix Projection"
    onPointerDownCapture={stopRestore} onWheelCapture={stopRestore} onKeyDownCapture={stopRestore}
    onBlurCapture={stopRestore} onChangeCapture={() => setBlocked("")}>
    {blocked && <p role="alert" className="error">{blocked}</p>}
    {completionError && <p role="alert" className="error">{completionError}</p>}
    {origin && !target && <p role="status">The previous step is no longer unique in this Matrix. Choose a current step.</p>}
    {other?.length ? <div aria-label="Other groups" className="wb-other-groups">
      {other.map(item => <div key={item.group_key}>{item.group_label}: {renderCompletion(item)}</div>)}
    </div> : null}
    {!plan || !progress ? <p>Active confirmed matrix found, but no previewable Matrix tokens are available.</p> : <>
      <ActionBar className="wb-progress-bar" label="Matrix progress">
        <strong><UiIcon name="grid"/>{active ? `${visible.size}/` : ""}{countLabel(plan.totalTokenCount,"step")}</strong>
        <span aria-live="polite" className={conflicts ? "wb-execution-conflict" : undefined}>
          {tested ? `${testedCount}/${steps.length} tested${unknown ? " · "+unknown+" unknown" : ""}${conflicts ? " · "+countLabel(conflicts,"conflict") : ""}`
          : tested === null ? "Tested unavailable" : "Tested · …"}</span>
        {completion ? <button type="button" className="wb-jump-groups" title="Go to group completion and descriptions"
          onClick={() => table.current?.querySelector(".wb-group-status")?.scrollIntoView({block:"nearest"})}>
          <span>{completed}/{countLabel(completion.groups.length,"group")} completed</span><UiIcon name="arrow-down"/>
        </button> : <span>{countLabel(columnCount,'group')} · {loadingGroups ? "…" : "Unknown"}</span>}
        <span className="wb-chapter-progress" title="Engineering decisions and drafts. Check linked measurements in Report.">
          <UiIcon name="reports"/>Ch. 6{drafts ? ` · ${countLabel(signed,"decision")} · ${countLabel(draftCount,"draft")}` : unavailable ? " · Unknown" : " · …"}
        </span>
        {drafts && <span>{written} written to Word</span>}
        {attention > 0 && <ActionButton icon="bell" size="compact" variant="quiet" className="wb-review"
          onClick={() => setFilter({search:"",filter:view.filter === "attention" ? "all" : "attention"})}
          aria-pressed={view.filter === "attention"}>{attention} to review</ActionButton>}
        <div className="wb-step-filters">
          <SearchField label="Search Matrix" placeholder="Test, group, step…" value={view.search}
            onChange={event => setFilter({...view,search:event.target.value})}/>
          <select className="cl-select" aria-label="Filter steps" value={view.filter}
            onChange={event => setFilter({...view,filter:event.target.value as Filter})}>
            {Object.entries(filters).map(([key,label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </div>
      </ActionBar>
      {outside && !waiting && <span role="status">Returned step is outside the filter. Change the filter to hide it.</span>}
      {unavailable && <span role="status">Chapter 6 status unavailable. Reopen the project to check it.</span>}
      {tested === null && <span role="status">Refresh the project to check step execution.</span>}
      <div className="runtime-console-matrix-projection-table-wrap" role="region" aria-label="Matrix steps" tabIndex={0}>
        <table className="runtime-console-matrix-projection-table" ref={table}
          style={{minWidth:`calc(var(--wb-test) + ${columnCount} * var(--wb-group))`}}>
          <colgroup><col className="wb-test"/>{plan.groupColumns.map(group => <col key={group.groupKey}/>)}</colgroup>
          <thead><tr>
            <th>Test item</th>
            {plan.groupColumns.map(({groupKey,groupLabel}) => {
              const group = progress.groups.get(groupKey);
              return <th key={groupKey} scope="col">{groupLabel}
                {group?.needs_review ? <span className="wb-needs-review" title="Review needed"> !</span>
                  : group?.completed ? <span className="wb-complete" title="Group completed"> ✓</span> : null}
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
                      const outcome = step.report === "word" ? step.record?.decision?.outcome : null;
                      return <span key={key} data-worksheet-outcome={outcome ?? ""}>
                        <MatrixStep step={step} selected={selected === cell} activate={activate} restoring={restoring}/>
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
            <tr className="runtime-console-matrix-meta-row wb-group-status">
              <th scope="row"><span>Status</span><br/>Group completed &amp; notes</th>
              {plan.groupColumns.map(({groupKey}) => {
                const item = progress.groups.get(groupKey);
                return <td key={groupKey}>{item ? renderCompletion(item) : loadingGroups
                  ? <div className="runtime-console-group-completion" style={{minHeight:78}} aria-busy="true">…</div>
                  : "Unavailable"}</td>;
              })}
            </tr>
          </tbody>
        </table>
      </div>
      <div className="wb-key">
        <span>{(Object.keys(executionLabels) as (keyof typeof executionLabels)[]).filter(state => executions.has(state))
          .map(state => executionMarks[state]+" "+executionLabels[state]).join(" · ")}</span>
        {Array.from(statuses).map(status => {
          const [label,mark] = reports[status];
          return mark ? <span key={status}>{mark} {label}</span> : null;
        })}
        {completion?.estimated_completion_date && <span>Estimated completion {completion.estimated_completion_date}</span>}
        <span>F2 / right-click for details</span>
      </div>
    </>}
  </section>;
}

function GroupCompletionControl({item, busy, disabled, onSave, dirtyGroups}: {
  busy: boolean;
  dirtyGroups: Set<string>;
  item: GroupCompletion["groups"][number];
  disabled: boolean;
  onSave: (changes: GroupCompletionUpdate) => void;
}): ReactElement {
  const savedDescription = item.description ?? "";
  // Every successful update returns all groups. A newer remote note for a
  // different group must never replace the operator's unsaved local text.
  const [edit, setEdit] = useState<{base:string; value:string} | null>(null);
  const description = edit?.value ?? savedDescription;
  const dirty = description !== savedDescription;
  const conflict = dirty && edit?.base !== savedDescription;
  useLayoutEffect(() => { if (edit && !dirty) setEdit(null); },[dirty,edit]);
  useLayoutEffect(() => {
    if (dirty) dirtyGroups.add(item.group_key);
    return () => { dirtyGroups.delete(item.group_key); };
  }, [dirty, dirtyGroups, item.group_key]);
  return <div className="runtime-console-group-completion">
    <label className="runtime-console-group-completion-check">
      <input type="checkbox" aria-label={`${item.group_label} completed`} checked={item.completed}
        disabled={disabled || conflict} onChange={(event) => onSave({completed: event.target.checked, ...(dirty ? {description} : {})})} />
      {item.needs_review ? "Review needed" : "Completed"}
    </label>
    <textarea aria-label={`${item.group_label} description`} placeholder="Notes" rows={2} maxLength={2000}
      value={description} disabled={disabled} onChange={event => setEdit({
        base:edit?.base ?? savedDescription,value:event.target.value,
      })} />
    {conflict && <div role="alert">Saved elsewhere · {savedDescription || "(empty)"}</div>}
    {dirty && <div className="wb-note-actions">
      {conflict ? <ActionButton size="compact" disabled={disabled}
        onClick={() => setEdit({base:savedDescription,value:description})}>Keep mine</ActionButton> :
        <IconButton icon="save" label={`Save ${item.group_label} description`} disabled={disabled}
          onClick={() => onSave({description})}/>}
      <IconButton icon="undo" label={`Revert ${item.group_label} description`} disabled={busy} onClick={() => setEdit(null)}/>
    </div>}
  </div>;
}

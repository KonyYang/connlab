import {useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {ApiRequestError, type Project} from '../../api/client';
import {getWorksheet, getWorksheetWord, type WorksheetPlan, type WorksheetWord, type WordGroup} from '../../api/resultsWorksheet';
import {ActionBar, ActionButton} from '../../components/common/Actions';
import {UiIcon} from '../../components/common/UiIcon';
import type {StepLink} from './stepLink';
import {compareGroup, locateTarget} from './worksheetComparison';
import './resultsWorksheet.css';

type Props = {
  project: Project;
  target: StepLink | null;
  back: () => void;
  openReport: (step: StepLink | null) => void;
};

type Read = {plan?: WorksheetPlan; word?: WorksheetWord; error?: string};
function useWorksheet(projectId: string, target: StepLink | null) {
  const [read, setRead] = useState<Read>({});
  useEffect(() => {
    const controller = new AbortController();
    const {signal} = controller;
    let active = true;
    async function load() {
      try {
        const plan = await getWorksheet(projectId, signal);
        if (!active) return;
        if (plan.project_id !== projectId || !locateTarget(plan, target)) {
          setRead({error: 'This step is no longer unique in the current Matrix. Return to Workbench and select a current step.'});
          return;
        }
        setRead({plan});
        try {
          const word = await getWorksheetWord(projectId, plan.matrix_id, signal);
          if (!active) return;
          if (word.project_id !== projectId || word.matrix_id !== plan.matrix_id) {
            setRead({error:'The Matrix changed during the check. Reopen this step from Workbench.'});
          } else setRead({plan, word});
        } catch (error) {
          if (!active) return;
          if (error instanceof ApiRequestError && error.status === 409) {
            setRead({error: 'The Matrix or report changed. Reopen this step from Workbench.'});
            return;
          }
          setRead({plan, error: 'Word could not be verified. Only the Matrix plan is shown. ' + (error as Error).message});
        }
      } catch (error) {
        if (active) setRead({error: 'Could not load this Matrix step. ' + (error as Error).message});
      }
    }
    void load();
    return () => { active = false; controller.abort(); };
  }, [projectId, target]);
  return read;
}

export default function ResultsWorksheet(props: Props) {
  const [attempt, retry] = useState(0);
  return <Sheet key={JSON.stringify([props.project.project_id,props.target,attempt])}
    {...props} retry={() => retry(a=>a+1)} />;
}

function Sheet({project, target, back, openReport, retry}: Props & {retry: () => void}) {
  const projectId = project.project_id;
  const identity = [project.display_project_id || project.project_no, project.product_name].filter(Boolean).join(' · ');
  const [entry] = useState(target);
  const {plan, word, error} = useWorksheet(projectId, entry);
  const [chosen, choose] = useState<string>();
  const location = plan && locateTarget(plan,target);
  const group = chosen ? plan?.groups.find(g => g.id === chosen) : location?.group;
  const comparison = useMemo(() => plan && group && compareGroup(plan,group,word), [plan, group, word]);
  const focused = useRef<HTMLTableCellElement>(null);
  const tab = useRef<HTMLButtonElement>(null);
  const table = useRef<HTMLDivElement>(null);
  const state = error ? 'unavailable' : word?.status ?? 'loading';
  const onTargetGroup = group && group === location?.group;
  useLayoutEffect(() => {
    if (!group) return;
    tab.current?.scrollIntoView?.({block:'nearest',inline:'nearest'});
    if (!onTargetGroup && table.current) table.current.scrollTop = 0;
    if (onTargetGroup && !chosen) focused.current?.focus({preventScroll:true});
    focused.current?.scrollIntoView?.({block:'center',inline:'nearest'});
  }, [group, onTargetGroup, chosen]);

  useLayoutEffect(() => {
    // Word text may change row heights. Never steal focus after the user moves away.
    if (word && focused.current && document.activeElement === focused.current) {
      focused.current.scrollIntoView?.({block:'nearest',inline:'nearest'});
    }
  }, [word]);

  return <section className="c6-page" aria-label="Chapter 6 · Test Results">
    <header className="c6-heading">
      <ActionButton icon="arrow-left" onClick={back}>Back to Workbench</ActionButton>
      <div className="c6-identity">{identity}</div>
      <ActionButton icon="reports" onClick={() => openReport(onTargetGroup ? target : null)}>Open full report</ActionButton>
    </header>
    <div className="c6-sheet" data-worksheet="" data-word-state={state}>
      <div className="c6-title"><h2>6. Test Results</h2>
        {plan && <span>Matrix Rev.{plan.revision}</span>}
        <span className="c6-readonly"><UiIcon name="lock" /> Read only</span>
      </div>
      {error && <div role="alert" className="c6-warning">{error}
        <ActionButton size="compact" icon="refresh" onClick={retry}>Retry</ActionButton></div>}
      {!plan && !error && <div role="status">Loading test results…</div>}
      {plan && group && comparison && <>
        <ActionBar className="c6-groups" label="Result groups">
          {plan.groups.map(g => <button type="button" key={g.id} ref={g === group ? tab : undefined}
            aria-pressed={g === group} onClick={() => choose(g.id)}>{g.label}</button>)}
        </ActionBar>
        <div className="c6-source" role="status">
          <UiIcon name={word?.groups.length ? 'file' : 'grid'}/>
          {state === 'loading' ? 'Matrix plan · Checking Word…' :
            state === 'none' ? 'Matrix plan · No project Word report' :
            state === 'preparing' ? 'Matrix plan · No published Word report' :
            word?.groups.length ? 'Word text · ' + word.file_name : 'Matrix plan only'}
        </div>
        {word?.notice && <div className={state === 'changed' || state === 'unavailable' || state === 'unbound' ? 'c6-warning' : 'c6-note'}>{word.notice}</div>}
        <div className="c6-label"><h3>{/^group\s/i.test(group.label) ? group.label : 'Group ' + group.label} Test Results</h3>
          <span>{group.rows.length} {group.rows.length === 1 ? 'step' : 'steps'}</span>
          {onTargetGroup && <strong>Step {target?.token} · Result</strong>}
        </div>
        {comparison.uncertain && <div className="c6-warning" role="alert">Word rows differ or cannot be matched uniquely. Unmatched steps show the plan only.</div>}
        <div className="c6-scroll" ref={table} key={group.id}>
          <table aria-label={'Test results for ' + group.label}>
            <TableHeader headers={comparison.headers}/>
            <tbody>{comparison.rows.map(({step,baseline,values,differences,unmatched},index) => {
              const selected = step === location?.row;
              return <tr className={selected ? 'is-target' : undefined} key={index}>
                {values.map((text,i) => <td key={i} data-result={i === 4 ? '' : undefined}
                  ref={i === 4 && selected ? focused : undefined}
                  tabIndex={i === 4 ? 0 : undefined}
                  aria-label={i === 4 ? 'Step ' + step.token + ' Result' + (text ? ' · ' + text : '') : undefined}>
                  {text}
                  {i === 4 && unmatched && <span className="c6-difference">Unmatched</span>}
                  {differences.includes(i) && <details className="c6-difference"><summary>Matrix differs</summary>
                    <span>{baseline[i] || '(blank)'}</span></details>}
                </td>)}
              </tr>;
            })}</tbody>
          </table>
        </div>
        {comparison.uncertain && <OriginalTables key={'source:' + group.id} groups={comparison.sources}/>}
        {comparison.extra.length > 0 && <details className="c6-original c6-warning">
          <summary>Word tables outside this Matrix · {comparison.extra.length}</summary>
          <OriginalTables groups={comparison.extra}/>
        </details>}
      </>}
    </div>
  </section>;
}

function OriginalTables({groups}: {groups: WordGroup[]}) {
  return <>{groups.map((source,index) =>
    <details key={index} className="c6-original"><summary>Original Word table · {source.label} · {index+1}</summary>
      <div className="c6-scroll"><table><TableHeader headers={source.headers}/>
        <tbody>{source.rows.map((row,j) => <tr key={j}>{row.map((value,k) => <td key={k}>{value}</td>)}</tr>)}</tbody>
      </table></div>
    </details>)}</>;
}

function TableHeader({headers}: {headers: string[]}) {
  return <thead><tr>{headers.map((label,i) => <th key={i} scope="col">{label}</th>)}</tr></thead>;
}

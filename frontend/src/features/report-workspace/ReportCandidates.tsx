import { ActionButton } from "../../components/common/Actions";
import { useEffect, useRef, useState } from 'react';
import {
  findReportCandidates, type CandidateFilters, type CandidatePage, type CandidateScope, type ReportCandidate,
} from '../../api/reportAuthoring';

const empty:CandidateFilters = {product_series:'',test_type:'',standard:'',report_number:''};
const labels = [['product_series','Product series'],['test_type','Test type'],['standard','Standard'],['report_number','Report number']] as const;
const origins = {project:'This project',materials:'Materials library',projects:'Project library'};

function sameProjectPath(path:string|undefined,relative:string) {
  if (!path) return false;
  const normalize = (value:string) => value.replaceAll('\\','/').toLowerCase();
  const key = normalize(relative);
  return key.includes('/') && ('/' + normalize(path)).endsWith('/' + key);
}

export function ReportCandidates({projectId,scope,disabled,select,currentPath}: {
  currentPath?:string;
  projectId:string;scope:CandidateScope;disabled:boolean;select:(item:ReportCandidate) => void;
}) {
  const project = scope === 'project';
  const [filters,setFilters] = useState(empty);
  const [result,setResult] = useState<CandidatePage>();
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  const sequence = useRef(0);
  async function search(offset:number,query:CandidateFilters) {
    const token = ++sequence.current;
    setBusy(true);
    setError('');
    if (!offset) setResult(undefined);
    try {
      const page = await findReportCandidates(projectId,scope,query,offset);
      if (token !== sequence.current) return;
      setResult(previous => {
        if (!offset || !previous) return page;
        const items = new Map([...previous.items,...page.items].map(item => [item.candidate_id,item]));
        return {...page,items:[...items.values()],warnings:[...new Set([...previous.warnings,...page.warnings])]};
      });
    } catch (cause) {
      if (token === sequence.current) setError(cause instanceof Error ? cause.message : 'Could not search reports. Check the folder and retry.');
    } finally {
      if (token === sequence.current) setBusy(false);
    }
  }
  useEffect(() => {
    if (project) void search(0,empty);
    return () => {sequence.current++;};
  },[projectId,project]);
  return <section className="report-candidates" aria-label={project ? 'Project Word files' : 'Report library'}>
    {!project && <form onSubmit={event => {event.preventDefault();if (!disabled && !busy) void search(0,filters);}}>
      {labels.map(([key,label]) => <label key={key}>{label}
        <input value={filters[key]} disabled={disabled || busy} onChange={event => {
          setFilters({...filters,[key]:event.target.value});setResult(undefined);setError('');
        }} />
      </label>)}
      <ActionButton icon="search" type="submit" disabled={disabled || busy}>Search library</ActionButton>
    </form>}
    {busy && <p role="status">Checking Word files…</p>}
    {error && <p role="alert">{error}</p>}
    {result?.warnings.map(warning => <p key={warning}>{warning}</p>)}
    {result && !busy && !result.items.length && !(project && result.warnings.length) && <p>{result.next_offset != null
      ? 'No matches in this batch. Continue searching the remaining files.'
      : project ? 'No matching Word reports found in this project.' : 'No matching reports. Try fewer filters or choose a local file.'}</p>}
    {result?.items.filter(item => !project || !sameProjectPath(currentPath,item.relative_path)).map(item => <div key={item.candidate_id} className="report-candidate">
      <div><strong>{item.file_name}</strong>
        <span>{[item.report_number,item.title].filter(Boolean).join(' · ')}</span>
        <small>{[origins[item.origin],item.relative_path,item.modified_at?.slice(0,16).replace('T',' ')].filter(Boolean).join(' · ')}</small>
      </div>
      <ActionButton icon="file" size="compact" type="button" disabled={disabled || busy}
        aria-label={project ? 'Continue with ' + item.relative_path : 'Select ' + item.file_name}
        onClick={() => select(item)}>{project ? 'Continue' : 'Select'}</ActionButton>
    </div>)}
    {result?.next_offset != null && <ActionButton icon="search" variant="quiet" size="compact" type="button" disabled={disabled || busy}
      onClick={() => void search(result.next_offset!,filters)}>Search more</ActionButton>}
    {project && !busy && <ActionButton icon="refresh" variant="quiet" size="compact" type="button" disabled={disabled}
      onClick={() => void search(0,empty)}>Refresh project files</ActionButton>}
  </section>;
}

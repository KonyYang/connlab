import {requestJson} from './client';
import type {WorksheetIdentity} from './resultsWorksheet';

type Scope=Partial<Record<'test'|'method'|'condition'|'requirement'|'description'|'phase'|'samples'|'sample_note',string>>;
type Text={result:string;comment:string};
type DocumentRow=Partial<Record<keyof Scope|keyof Text|'method_requirement'|'issue',string|null>> &
  {method_row?:number|null;method_table?:number|null};
type PreviousSignature=Text & {
  matrix_id:string;version:number;scope:Scope|null;
  decision:{outcome:string;confirmed_by:string;confirmed_at:string};
};
type Round={id:string;state:'request'|'complete'|'cancel';sequence:number;occurred_at:string;recorded_at:string};
type Source={
  sample_ids?:string[];result_id?:string;
  metric?:string|null;summary?:string|null;confirmed_at?:string|null;source_sha256?:string|null;
  source_fingerprint?:string|null;baseline_id?:string|null;baseline_source_sha256?:string|null;
};
export type StepBasis=WorksheetIdentity & {
  project_id:string;matrix_id:string;group_label:string;revision:number;matrix:Scope;
  previous:{matrix_id:string;revision:number;scope:Scope;stable:boolean}|null;
  word:DocumentRow|null;prior:{sha256:string;values:DocumentRow|null;issue:string}|null;
  basis:string;status:string;file_name:string;issue:string;history:PreviousSignature|null;
  continued:boolean;draft_version:number;rounds:Round[];measurements:Source[];
  metrics?:string[];
};
export function getWorksheetBasis(project:string,matrix:string,step:WorksheetIdentity,signal:AbortSignal) {
  const query=new URLSearchParams({matrix_id:matrix,...step});
  const url='/api/projects/'+encodeURIComponent(project)+'/report-workspace/authoring/worksheet/basis?';
  return requestJson<StepBasis>(url+query,{signal});
}

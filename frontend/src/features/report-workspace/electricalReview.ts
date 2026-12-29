import type {ReportMatrixStep} from '../../api/reportAuthoring';

export type Measurement = {
  sample_id: string; pair: string; raw_value: string; value: string | null; source_unit: string;
  unit: string; comparator?: string; source_cells: Record<string, string>; raw_condition?: string;
};
export type Block = {
  block_id: string; anchor: string; sheet_name: string; metric: string; stage: string; summary: string;
  breakdown_sources?: Record<string,{ observation: string; raw: string }>; other_gaps?: boolean;
  statistics?: Record<string,string>; record_count: number; issues: string[]; reason: string; target: ReportMatrixStep | null;
  candidates: ReportMatrixStep[]; missing: boolean; confirmed: string[]; records: Measurement[];
};
export type Preview = { source_id: string; source_sha256?:string; matrix_id?:string; preview_sha256: string; blocks: Block[] };
export type Choice = { edited?:boolean; target: number; checked: boolean; mapping: string; observation: string; statistic: string; outcome: string; reason: string };

export function reviewText(block:Block, edit:Choice) {
  const step=block.candidates[edit.target];
  return [block.sheet_name+'!'+block.anchor,block.stage,block.metric,
    step && 'Group '+step.group_label+' · Step '+step.step_token,edit.checked?'Selected':'Excluded',
    edit.statistic,edit.observation,edit.mapping,edit.outcome,edit.reason].filter(Boolean).join(' · ');
}

export function restoreElectricalReview(previous:Preview|null, values:Record<string,Choice>, next:Preview, saved:string[]) {
  const choices:Record<string,Choice>={};
  const earlier:string[]=[];
  const same=previous?.source_id===next.source_id && !!previous.preview_sha256 &&
    previous.preview_sha256===next.preview_sha256 && previous.matrix_id===next.matrix_id &&
    previous.source_sha256===next.source_sha256;
  const changed=previous && !same && !saved.length;
  for (const b of next.blocks) {
    const target=b.candidates.findIndex(s=>s.group_id===b.target?.group_id &&
      s.row_id===b.target?.row_id && s.step_token===b.target?.step_token);
    choices[b.block_id]={target,checked:!changed && target>=0 && !b.issues.length && !b.confirmed.length,
      mapping:'',observation:'',statistic:'maximum',outcome:'pending',reason:''};
  }
  for (const block of previous?.blocks ?? []) {
    const id=block.block_id;
    const edit=values[id];
    if (!edit || saved.includes(id)) continue;
    const fresh=next.blocks.find(candidate=>candidate.block_id===id);
    // The signed preview covers the source, Matrix and all block facts.
    // After a partial adoption, only identical unaffected blocks can resume.
    const sibling=saved.length && !!previous?.matrix_id && previous.matrix_id===next.matrix_id &&
      !!previous.source_sha256 && previous.source_sha256===next.source_sha256 && previous.source_id===next.source_id;
    if (fresh && (same || sibling) && JSON.stringify(fresh)===JSON.stringify(block)) {
      choices[id]=edit;
    } else if (edit.edited) {
      if (fresh) choices[id].checked=false;
      earlier.push(reviewText(block,edit));
    }
  }
  return {choices,earlier};
}

import {expect,it} from 'vitest';
import type {ConfirmedMatrixTestRecordPreview} from '../../api/client';
import type {WorksheetDraft} from '../../api/resultsWorksheet';
import {buildMatrixProjectionViewModel} from './projectWorkbenchMatrixProjectionSelectors';
import {buildProgress, matchesProgress, reportLabel, reports} from './matrixProgress';

const plan=buildMatrixProjectionViewModel({
  project_id:'p',confirmed_matrix_id:'m',
  groups:[{group_key:'g',group_label:'A',sample_quantity_expression:'3+3',step_count:1,steps:[{
    raw_token:'2(a)',confirmed_group_id:'g',confirmed_row_id:'r',report_step_token:'2(a)',sequence:2,
    test_item:'Thermal Shock',method:'Test',condition:'',section:'6',requirement:'No damage',
  }]}],
} as ConfirmedMatrixTestRecordPreview);
const row:WorksheetDraft={
  group_id:'g',row_id:'r',step_token:'2(a)',basis:'a'.repeat(64),base_result:'',base_comment:'',
  result:'No damage',comment:'Pass',observation:'No damage',version:3,
  decision:{outcome:'pass',confirmed_by:'QA',confirmed_at:'2026-12-17'},
};

it('uses only one matching Tested record, independently of a Pass and a Word receipt', () => {
  const drafts = {project_id:'p',matrix_id:'m',editable:true,reason:'',rows:[{...row,word_state:'written' as const}]};
  const match = {group_id:'g',row_id:'r',step_token:'2(a)',state:'tested' as const};
  const snapshot = {project_id:'p',matrix_id:'m',revision:1,rows:[match]};
  const stepFor = (tested:typeof snapshot) =>
    Array.from(buildProgress(plan,null,drafts,tested).steps.values())[0];
  const step = stepFor(snapshot);
  expect(step.execution).toBe('tested');
  expect(matchesProgress(step,{search:'',filter:'tested'})).toBe(true);
  for (const invalid of [{project_id:'other'}, {matrix_id:'other'}, {rows:[match,match]},
    {rows:[{...match,step_token:'2'}]}, {rows:[{...match,row_id:'other'}]}, {rows:[{...match,group_id:'other'}]}]) {
    const unknown = stepFor({...snapshot,...invalid});
    expect(unknown.execution).toBe('unknown');
    expect(matchesProgress(unknown,{search:'',filter:'not_tested'})).toBe(false);
    expect(reportLabel(unknown)).toBe('Recorded Pass · Written to Word');
  }
});

it.each([
  ['ready','Recorded Pass · Not yet written',true],
  ['written','Recorded Pass · Written to Word',true],
  ['outdated','Review again · Previous result in Word',false],
  ['conflict','Check Word · Conflicting result',false],
] as const)('distinguishes %s from execution and completion', (word_state,label,valid)=>{
  const progress=buildProgress(plan,null,{
    project_id:'p',matrix_id:'m',editable:true,reason:'',rows:[{...row,word_state,decision:valid?row.decision:null}],
  });
  const [step]=Array.from(progress.steps.values());
  expect(reportLabel(step)).toBe(label);
  if (word_state==='written') expect(reports[step.report]).toEqual(['Written to Word','W']);
  if (!valid) expect(reports[step.report][1]).toBe('!');
  expect(matchesProgress(step,{search:'',filter:'signed'})).toBe(valid);
  expect(matchesProgress(step,{search:'',filter:'attention'})).toBe(!valid);
  expect(step.group).toBeUndefined();
});



it('keeps a stale Word warning visible when another source becomes linked',()=>{
  const progress=buildProgress(plan,null,{
    project_id:'p',matrix_id:'m',editable:true,reason:'',blocked:[row],
    rows:[{...row, decision:null,word_state:'outdated'}],
  });
  const [step]=Array.from(progress.steps.values());
  expect(reportLabel(step)).toContain('Previous result in Word');
  expect(matchesProgress(step,{search:'',filter:'linked'})).toBe(true);
  expect(matchesProgress(step,{search:'',filter:'signed'})).toBe(false);
});

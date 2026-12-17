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

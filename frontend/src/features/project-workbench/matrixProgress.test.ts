import {expect,it} from 'vitest';
import type {ConfirmedMatrixTestRecordPreview} from '../../api/client';
import type {GroupCompletion,StepStatus} from '../../api/client';
import {buildMatrixProjectionViewModel} from './projectWorkbenchMatrixProjectionSelectors';
import {buildProgress, matchesProgress, reportLabel, reports} from './matrixProgress';

const plan=buildMatrixProjectionViewModel({
  project_id:'p',confirmed_matrix_id:'m',
  groups:[{group_key:'g',group_label:'A',sample_quantity_expression:'3+3',step_count:1,steps:[{
    raw_token:'2(a)',confirmed_group_id:'g',confirmed_row_id:'r',report_step_token:'2(a)',sequence:2,
    test_item:'Thermal Shock',method:'Test',condition:'',section:'6',requirement:'No damage',
  }]}],
} as ConfirmedMatrixTestRecordPreview);
const match={group_id:'g',row_id:'r',step_token:'2(a)',state:'tested',verified_pass:true,decision:'pass',written:true} as StepStatus;
function stepFor(rows:StepStatus[],scope={}) {
  const snapshot={project_id:'p',confirmed_matrix_id:'m',groups:[{group_key:'g',group_id:'g',steps:rows}],...scope} as GroupCompletion;
  return Array.from(buildProgress(plan,snapshot).steps.values())[0];
}

it('requires one complete matching identity for both execution and evidence',()=>{
  const step=stepFor([match]);
  expect(matchesProgress(step,{search:'',filter:'tested'})).toBe(true);
  expect(reportLabel(step)).toBe('Verified Pass · Written to Word');
  for (const invalid of [stepFor([match],{project_id:'other'}),stepFor([match],{confirmed_matrix_id:'other'}),
    stepFor([match,match]),stepFor([{...match,step_token:'2'}]),stepFor([{...match,row_id:'other'}]),
    stepFor([{...match,group_id:'other'}])]) {
    expect(invalid.execution).toBe('unknown');
    expect(matchesProgress(invalid,{search:'',filter:'not_tested'})).toBe(false);
    expect(reportLabel(invalid)).not.toContain('Pass');
    expect(invalid.written).toBe(false);
  }
});

it.each([
  ['ready','Verified Pass · Not yet written',true],
  ['written','Verified Pass · Written to Word',true],
  ['outdated','Review again · Previous result in Word',false],
  ['conflict','Check Word · Conflicting result',false],
] as const)('distinguishes %s from execution and completion', (word_state,label,valid)=>{
  const step=stepFor([{...match,word_state,verified_pass:valid,decision:valid?'pass':null,written:word_state==='written',review_required:!valid}]);
  expect(reportLabel(step)).toContain(label);
  if (word_state==='written') expect(reports[step.report]).toEqual(['Written to Word','W']);
  if (!valid) expect(reports[step.report][1]).toBe('!');
  expect(matchesProgress(step,{search:'',filter:'signed'})).toBe(valid);
  expect(matchesProgress(step,{search:'',filter:'attention'})).toBe(!valid);
  expect(step.execution).toBe("tested");
});



it('keeps a stale Word warning visible when another source becomes linked',()=>{
  const step=stepFor([{...match,linked:true,decision:null,verified_pass:false,written:false,word_state:'outdated'}]);
  expect(reportLabel(step)).toContain('Previous result in Word');
  expect(matchesProgress(step,{search:'',filter:'linked'})).toBe(true);
  expect(matchesProgress(step,{search:'',filter:'signed'})).toBe(false);
});

it.each(['on_hold','stopped'] as const)('locates pending retests separately from original execution while %s',status=>{
  const step=stepFor([],{groups:[{group_key:'g',group_id:'g',status,completed:false,
    steps:[{...match,retest_id:'round-2'}]}]});
  for (const filter of ['tested',status,'retest_required','open'] as const)
    expect(matchesProgress(step,{filter,search:'2(a)'})).toBe(true);
  expect(matchesProgress(step,{filter:'remaining',search:''})).toBe(false);
  expect(matchesProgress(step,{filter:'retest_required',search:'2(b)'})).toBe(false);
  expect(matchesProgress(stepFor([match]),{filter:'retest_required',search:''})).toBe(false);
});

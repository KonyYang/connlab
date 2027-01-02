import {expect,it} from 'vitest';
import type {ConfirmedMatrixTestRecordPreview} from '../../api/client';
import type {GroupCompletion,StepStatus} from '../../api/client';
import {buildMatrixProjectionViewModel} from './projectWorkbenchMatrixProjectionSelectors';
import {buildProgress, executionLabel, matchesProgress, reportLabel, reports, stepMarkers, stepCaption, stepMarker, markerLabels, type StepMarker} from './matrixProgress';

const plan=buildMatrixProjectionViewModel({
  project_id:'p',confirmed_matrix_id:'m',
  groups:[{group_key:'g',group_label:'A',sample_quantity_expression:'3+3',step_count:1,steps:[{
    raw_token:'2(a)',confirmed_group_id:'g',confirmed_row_id:'r',report_step_token:'2(a)',sequence:2,
    test_item:'Thermal Shock',method:'Test',condition:'',section:'6',requirement:'No damage',
  }]}],
} as ConfirmedMatrixTestRecordPreview);
it.each([
  [{},['tested']],
  [{reported_fail:true,review_required:true},['reported','review']],
  [{verified_fail:true,retest_id:'request'},['fail','retest']],
  [{verified_pass:true,retest_id:'request'},['tested','retest']],
  [{previous_fail:true,retest_review:true},['review','recheck']],
  [{state:'not_tested',verified_pass:true},['not_tested','review']],
  [{pending:true,review_required:true,pending_only:true},['pending']],
  [{pending:true,review_required:true},['pending','review']],
  [{saved_result:'Refer',reported_fail:true},['reported']],
  [{verified_pass:true,restriction:'conflict'},['conflict']],
  [{verified_pass:true},['pass']],
  [{state:'not_tested'},['not_tested']],
  [{state:'unknown'},['unknown']],
] as [Partial<StepStatus>,string[]][])('projects independent risks without upgrading a candidate: %o',(overrides,expected)=>{
  const step=stepFor([{...match,verified_pass:false,decision:null,...overrides}]);
  expect(stepMarkers(step)).toEqual(expected);
  if(!expected.includes('pass')) expect(reportLabel(step)).not.toContain('Verified Pass');
  if(overrides.retest_id) expect(matchesProgress(step,{search:'',filter:'retest_required'})).toBe(true);
  if(overrides.reported_fail) expect(matchesProgress(step,{search:'',filter:'reported'})).toBe(true);
});
it('does not present missing evidence as explicit non-execution or a pass',()=>{
  expect(stepMarkers(stepFor([]))).toEqual(['unavailable']);
});

const match={group_id:'g',row_id:'r',step_token:'2(a)',state:'tested',verified_pass:true,decision:'pass',written:true} as StepStatus;
it('keeps a compound test as one plan step while showing the detail count',()=>{
  const detail_summary={finished:2,applicable:3,total:3,passed:2,failed:0,references:0,review:0};
  const pending=stepFor([{...match,verified_pass:false,state:'not_tested',outcome:'pending',finished:false,detail_summary}]);
  expect(executionLabel(pending)).toBe('2/3 details complete');
  expect(matchesProgress(pending,{search:'',filter:'remaining'})).toBe(true);
  const complete=stepFor([{...match,verified_pass:false,outcome:'refer',finished:true,
    detail_summary:{...detail_summary,finished:3,references:1}}]);
  expect(executionLabel(complete)).toBe('3/3 details complete · Done');
  expect(matchesProgress(complete,{search:'',filter:'remaining'})).toBe(false);
});
function stepFor(rows:StepStatus[],scope={}) {
  const snapshot={project_id:'p',confirmed_matrix_id:'m',groups:[{group_key:'g',group_id:'g',steps:rows}],...scope} as GroupCompletion;
  return Array.from(buildProgress(plan,snapshot).steps.values())[0];
}

it.each([
  [{saved_comment:'Pass',verified_pass:true}, '✓'],
  [{saved_comment:'Pass'}, '◐'],
  [{saved_comment:'Pass',state:'unknown',verified_pass:true}, ''],
  [{saved_comment:'Pass',state:'not_tested'}, ''],
  [{saved_comment:'Fail',verified_fail:true}, '×'],
  [{saved_comment:'Failed',verified_fail:true}, '×'],
  [{saved_comment:'Failed',reported_fail:true,review_required:true,evidence_review_required:true,reasons:['Confirm failure']}, '×'],
  [{saved_comment:'Fail',reported_fail:true,review_required:true,evidence_review_required:true,reasons:['Basis','Confirm failure']}, '×'],
  [{saved_comment:'Failed',reported_fail:true,review_required:true,restriction:'conflict',retest_id:'new'}, '×'],
  [{saved_comment:'Fail',reported_fail:true,review_required:true}, '×'],
  [{saved_comment:'Pending',pending:true,review_required:true,pending_only:true}, '?'],
  [{saved_comment:'Pending',pending:true,review_required:true}, '?'],
  [{saved_comment:'N/A'}, '/'],
  [{saved_comment:'N/A',restriction:'not_applicable'}, '/'],
  [{saved_comment:'Refer'}, '●'],
  [{saved_comment:' Acceptable '}, '◐'],
  [{saved_comment:'See attached data'}, '✎'],
  [{saved_comment:'Refer',review_required:true}, '●'],
  [{saved_comment:'Pass',retest_id:'new',verified_pass:true}, '◐'],
  [{verified_fail:true,retest_id:'new'}, '×'],
  [{previous_fail:true,retest_review:true}, '!'],
  [{restriction:'conflict'}, '!'],
  [{restriction:'incomplete'}, '△'],
] as [Partial<StepStatus>,string][])('shows a single status with compatibility responses: %o',(facts,expected)=>{
  const step=stepFor([{...match,decision:null,verified_pass:false,...facts}]);
  expect(markerLabels[stepMarker(step)][0]).toBe(expected);
  expect(matchesProgress(step,{filter:'fail',search:''})).toBe(!!facts.verified_fail);
});

it.each([
  [{outcome:'not_started',state:'not_tested',pending:true,saved_comment:'Pending'},'not_tested',true],
  [{outcome:'not_started',state:'unknown',saved_comment:'Fail'},'not_tested',true],
  [{outcome:'not_started',state:'not_tested',word_state:'conflict',review_required:true,reported_fail:true,
    retest_review:true},'not_tested',true],
  [{outcome:'pending'},'pending',true],
  [{outcome:'ongoing',word_state:'conflict',review_required:true},'tested',true],
  [{outcome:'incomplete'},'tested',true],
  [{outcome:'refer',finished:true},'refer',false],
  [{outcome:'pass',finished:true,verified_pass:true},'pass',false],
  [{outcome:'acceptable',finished:true,verified_pass:true},'acceptable',false],
  [{outcome:'fail',finished:true,verified_fail:true},'fail',false],
  [{outcome:'not_applicable',restriction:'not_applicable'},'not_applicable',false],
  [{outcome:'review',result_conflict:'Check result',review_required:true},'review',true],
  [{outcome:'pending',result_conflict:'Check result',review_required:true},'pending',true],
  [{outcome:'pass',retest_id:'new'},'tested',true],
] as [Partial<StepStatus>,StepMarker,boolean][])('uses the current outcome and remaining scope: %o',(facts,expected,remaining)=>{
  const step=stepFor([{...match,decision:null,verified_pass:false,finished:false,...facts}]);
  expect(stepMarker(step)).toBe(expected);
  expect(matchesProgress(step,{filter:'remaining',search:''})).toBe(remaining);
  expect(matchesProgress(step,{filter:'pending',search:''})).toBe(facts.outcome==='pending');
  expect(matchesProgress(step,{filter:'attention',search:''})).toBe(
    facts.outcome!=='not_started' && facts.outcome!=='ongoing' && !!facts.review_required,
  );
});

it('keeps management review in the attention filter when a failure has its own flag',()=>{
  const steps=[{...match,verified_pass:false,reported_fail:true,review_required:true,reasons:['Confirm failure']}];
  const group={group_key:'g',group_id:'g',steps,management:{review:true}};
  const step=stepFor(steps,{groups:[group]});
  expect(stepMarker(step)).toBe('fail');
  expect(matchesProgress(step,{filter:'attention',search:''})).toBe(true);
});

it('requires one complete matching identity for both execution and evidence',()=>{
  const step=stepFor([match]);
  expect(matchesProgress(step,{search:'',filter:'tested'})).toBe(true);
  expect(reportLabel(step)).toBe('Verified Pass · Saved in report');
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
  ['written','Verified Pass · Saved in report',true],
  ['outdated','Review again · Previous result in report',false],
  ['conflict','Check report · Conflicting result',false],
] as const)('distinguishes %s from execution and completion', (word_state,label,valid)=>{
  const step=stepFor([{...match,word_state,verified_pass:valid,decision:valid?'pass':null,written:word_state==='written',review_required:!valid}]);
  expect(reportLabel(step)).toContain(label);
  if (word_state==='written') expect(reports[step.report]).toEqual(['Saved in report','R']);
  if (!valid) expect(reports[step.report][1]).toBe('!');
  expect(matchesProgress(step,{search:'',filter:'signed'})).toBe(valid);
  expect(matchesProgress(step,{search:'',filter:'attention'})).toBe(!valid);
  expect(step.execution).toBe("tested");
});



it('names a verified basis difference while preserving genuine execution and text conflicts',()=>{
  const facts={...match,verified_pass:false,decision:null,word_state:'conflict' as const,
    body_basis_review:true,review_required:true};
  const step=stepFor([facts]);
  expect(stepCaption(step)).toBe('Check basis');
  expect(reportLabel(step)).toContain('Check basis');
  expect(reportLabel(step)).not.toContain('Conflicting result');
  expect(stepCaption(stepFor([{...facts,reported_fail:true,saved_comment:'Failed'}])))
    .toBe('Fail reported · Check basis');
  expect(stepCaption(stepFor([{...facts,pending:true}]))).toBe('Pending · Check basis');
  expect(stepCaption(stepFor([{...facts,restriction:'conflict'}]))).toBe('Conflict');
  expect(stepCaption(stepFor([{...facts,body_basis_review:false}]))).toBe('Conflict');
});

it('keeps a stale Word warning visible when another source becomes linked',()=>{
  const step=stepFor([{...match,linked:true,decision:null,verified_pass:false,written:false,word_state:'outdated'}]);
  expect(reportLabel(step)).toContain('Previous result in report');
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

it.each([
  [{state:'unknown'},'Not recorded'],
  [{state:'not_tested'},'Not tested'],
  [{saved_comment:'Pass'},'Tested'],
  [{state:'unknown',pending:true},'Pending · Not recorded'],
  [{state:'tested',pending:true},'Tested · Pending'],
  [{state:'unknown',pending:true,pending_only:true,evidence_review_required:true,review_required:true},'Pending · Not recorded'],
  [{pending:true,body_basis_review:true,evidence_review_required:true,review_required:true},'Pending · Check basis'],
  [{saved_comment:'N/A'},'N/A · Review'],
  [{restriction:'not_applicable'},'N/A'],
  [{saved_comment:'Refer'},'Refer · To decide'],
  [{saved_comment:'Acceptable'},'Acceptable · To decide'],
  [{reported_fail:true,review_required:true},'Fail reported · Review'],
  [{verified_fail:true,retest_id:'open'},'× Fail · Retest'],
  [{verified_pass:true,retest_id:'open'},'Retest'],
  [{verified_pass:true},'✓ Pass'],
  [{verified_pass:true,state:'unknown'},'Pass · Not recorded'],
  [{previous_fail:true,retest_review:true},'Check retest'],
  [{saved_comment:'Pass',body_basis_review:true,review_required:true},'Check basis'],
  [{saved_comment:'Pass',word_state:'conflict',review_required:true},'Conflict'],
] as [Partial<StepStatus>,string][])('explains the current step without decoding symbols: %o',(overrides,expected)=>{
  const step=stepFor([{...match,verified_pass:false,decision:null,...overrides}]);
  expect(stepCaption(step)).toBe(expected);
});

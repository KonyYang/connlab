import {expect,it,vi} from 'vitest';
import {requestJson} from './client';
import {recordTested} from './tested';
import {saveWorksheetDraft, type WorksheetWrite} from './resultsWorksheet';
import {saveReport,type SaveRequest} from './reportSave';

vi.mock('./client',()=>({requestJson:vi.fn()}));
vi.mock('./reportEvidenceChanges',()=>({resultChanged:vi.fn()}));

it('keeps an in-flight Tested request, body autosave and direct report save from competing for the same project lock', async()=>{
  const request=vi.mocked(requestJson);
  let finish!:()=>void;
  request.mockReturnValueOnce(new Promise(resolve=>{finish=()=>resolve({});})).mockResolvedValue({});
  const progress=recordTested('A',{action:'test',group_id:'g',row_id:'r',step_token:'1',matrix_id:'m',revision:1,request_id:'id'});
  const draft=saveWorksheetDraft('A',{} as WorksheetWrite);
  const word=saveReport('A',{} as SaveRequest);
  await saveWorksheetDraft('B',{} as WorksheetWrite);
  expect(request.mock.calls.map(([url])=>url.split('/').at(-1))).toEqual(['tested','drafts']);
  expect(request.mock.calls[1][0]).toContain('/B/');
  finish();
  await Promise.all([progress,draft,word]);
  expect(request.mock.calls.map(([url])=>url.split('/').at(-1))).toEqual(['tested','drafts','drafts','save']);
});

import {act,cleanup,fireEvent,render,renderHook,screen} from '@testing-library/react';
import {afterEach,expect,it,vi} from 'vitest';
import {ReportVisit,ReportHandoff,useReportVisit,type EditedCell,type ReportActivity} from './ReportVisit';
import {useEditorHandoff} from './useEditorHandoff';
import {checkDiscardScope} from './verifiedRead';
import type {Draft} from './reportDrafts';
import {LocalEdits,reviewItems} from './LocalEdits';

afterEach(cleanup);
const steps=['2','3a','1'].map(token=>({group_id:'g',row_id:'row'+token,step_token:token,group_label:'8',test_item:'Check'}));
const step={projectId:'P',matrix:'M',group:'g',row:'row3a',token:'3a'};
const comment:EditedCell={step,field:'comment'};

it('keeps the same input and unresolved request across the Workspace visit, then releases both with the project',()=>{
  const open=vi.fn();
  function Report() {
    const visit=useReportVisit()!;
    return <input aria-label="Local wording" onChange={()=>visit.publish({pending:'request-P-41',dirty:true})}/>;
  }
  const view=(key:string,active:boolean)=><ReportVisit key={key} active={active} report={<Report/>}>
    <ReportHandoff open={open}/>
  </ReportVisit>;
  const root=render(view('P',true));
  const input=screen.getByRole('textbox') as HTMLInputElement;
  fireEvent.change(input,{target:{value:'Local value'}});
  root.rerender(view('P',false));
  expect(screen.queryByRole('textbox')).toBeNull();
  expect(screen.getByRole('alert').textContent).toContain('request-P-41');
  fireEvent.click(screen.getByRole('button',{name:'Return to Report'}));
  expect(open).toHaveBeenCalledOnce();
  root.rerender(view('P',true));
  expect(screen.getByRole('textbox')).toBe(input);
  expect(input.value).toBe('Local value');
  root.rerender(view('Q',false));
  expect(screen.queryByRole('alert')).toBeNull();
  expect(input.isConnected).toBe(false);
});

it('returns to the column at Save while Last edit records only the actual change and uses the Matrix token',()=>{
  const onActivity=vi.fn<(activity:ReportActivity)=>void>();
  const initial={matrix:'M',steps,revision:1,entries:{},dirty:true,saving:false,inResults:true,readFailed:false,onActivity};
  const {result,rerender}=renderHook((props:Parameters<typeof useEditorHandoff>[0])=>useEditorHandoff(props),{initialProps:initial});
  act(()=>{
    result.current.onCellEdit(step,'result');
    result.current.onCellFocus(comment);
  });
  rerender({...initial,saving:true});
  rerender({...initial,revision:2,dirty:false,inResults:undefined,lastReceipt:{requestId:'req',summary:'Report saved.',revision:2}});
  expect(result.current.resumeCell).toEqual(comment);
  expect(onActivity.mock.lastCall?.[0].label).toBe('Group 8 · Step 3a · Result');
});

it('keeps the range of the last edit when browsing the same step number in another group',()=>{
  const {result}=renderHook(()=>useEditorHandoff({matrix:'M',steps,revision:1,entries:{},
    dirty:false,saving:false,inResults:true,readFailed:false}));
  const selection={text:'Pending',start:1,end:4,direction:'backward' as const};
  act(()=>{
    result.current.onCellEdit(comment.step,comment.field);
    result.current.onCellLeave({...comment,selection});
    result.current.onCellLeave({...comment,step:{...step,group:'other'}});
  });
  expect(result.current.editing).toEqual({...comment,selection});
});

it('rejects an incomplete cross-chapter read, even when the latest group is present',()=>{
  const chapters=[{id:'orig',number:6,title:'6. Test results',blocks:[]}];
  const entries={notes:{chapter:'orig',edits:{},title:'Notes',notes:{group_id:'A',items:[]}},
    photos:{chapter:'orig',edits:{},title:'Photos',photoGroup:{id:'B'}}} as unknown as Record<string,Draft>;
  const review={items:[],entries,chapters,revision:5,change:0,targets:[]};
  const notes={group_id:'A',group_label:'Group A',report_notes:[]};
  const photos={group_id:'B',group_label:'Group B',photo_plan:{start:1,groups:[]}};
  const next={...chapters[0],id:'new'};
  for (const result_photos of [[photos],[notes],[notes,photos,photos],[{...notes,notes_issue:'Unavailable'},photos]]) {
    expect(()=>checkDiscardScope(review,[{...next,result_photos}])).toThrow(/Cannot uniquely verify/);
  }
  expect(()=>checkDiscardScope(review,[{...next,result_photos:[notes,photos]}])).not.toThrow();
});

it('includes equipment, cleared fields and the correct revision in the selectable review before discard',()=>{
  const review=reviewItems({},steps,12,new Map([['Group 8 · Step 3a · Result',''] ]),1,[step],
    [{key:'d',id:'DG-L-0312',values:{source:'manual',fields:['Handwritten']}}]);
  render(<LocalEdits review={review}/>);
  expect(screen.getByText('Local edits · Revision 12')).toBeTruthy();
  expect(screen.getByText('Cleared')).toBeTruthy();
  expect(screen.getByText('7. Equipment')).toBeTruthy();
  expect(screen.getByText(/DG-L-0312 · Handwritten/)).toBeTruthy();
});

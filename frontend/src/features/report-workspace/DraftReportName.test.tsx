import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { ReportChapter } from '../../api/reportChapters';
import { saveDraftReportName, type ReportAuthoringState } from '../../api/reportAuthoring';
import { DraftReportName } from './DraftReportName';

vi.mock('../../api/reportAuthoring', () => ({saveDraftReportName: vi.fn()}));
afterEach(() => {cleanup(); vi.clearAllMocks();});

const state = {
  project_id: 'p', revision: 3, context: {dl_number: 'DL-2026-12-003'},
  outputs: [{ output_id: 'out' }],
  live: {status: 'preparing', file_name: 'DL-2026-12-003 Thermal Shock Report_Rev_A.docx'},
} as unknown as ReportAuthoringState;
const header: ReportChapter = {number:0, title:'Header', id:'header', blocks:[
  {id:'t', kind:'paragraph', editable:true, text:'Thermal Shock Testing', field_key:'title',
    header_area:'first',header_variant:'First page',label:'Title'},
]};
const props = { state, header, disabled:false, beginOperation:()=>vi.fn(), onChanged:vi.fn() };

it('previews the complete name, preserves the header and retries only after an explicit choice', async()=>{
  const proto = HTMLDialogElement.prototype;
  const original = {showModal:proto.showModal,close:proto.close};
  Object.assign(proto,{showModal(this:HTMLDialogElement){this.open=true;},close(this:HTMLDialogElement){this.open=false;}});
  try {
    vi.mocked(saveDraftReportName).mockRejectedValueOnce(new Error('Another report exists.')).mockResolvedValueOnce(state);
    render(<DraftReportName {...props}/>);
    fireEvent.click(screen.getByRole('button',{name:'Edit draft filename'}));
    fireEvent.click(screen.getByRole('button',{name:'Use Word title'}));
    expect(screen.getByText('DL-2026-12-003 Thermal Shock Testing Report_Rev_A.docx')).toBeTruthy();
    expect(saveDraftReportName).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button',{name:'Set filename'}));
    expect(await screen.findByText('Another report exists.')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Product and test wording'),{target:{value:'Manual name'}});
    fireEvent.click(screen.getByRole('button',{name:'Set filename'}));
    await waitFor(()=>expect(props.onChanged).toHaveBeenCalledOnce());
    expect(saveDraftReportName).toHaveBeenLastCalledWith('p',3,'out','Manual name');
    expect(screen.queryByRole('dialog')).toBeNull();
  } finally {Object.assign(proto,original);}
});

it('never offers to rename a bound file or an existing file awaiting replacement',()=>{
  const view=render(<DraftReportName {...props} state={{...state,live:{...state.live!,status:'current'}}}/>);
  expect(screen.queryByRole('button')).toBeNull();
  view.rerender(<DraftReportName {...props} state={{...state,live:{...state.live!,replacement_pending:true}}}/>);
  expect(screen.queryByRole('button')).toBeNull();
});

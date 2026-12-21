import { useState } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { getChapterPatterns, type ReportTableNote } from '../../api/reportChapters';
import { TableNotes } from './TableNotes';

vi.mock('../../api/reportChapters',()=>({
  getChapterPatterns:vi.fn().mockResolvedValue([]),inspectChapterPatterns:vi.fn(),saveChapterPattern:vi.fn(),
}));
const button=(name:string)=>screen.getByRole('button',{name});
function field(number:number,initial:ReportTableNote[]=[]) {
  const changed=vi.fn();
  function Editor({hash,disabled=false}:{hash:string;disabled?:boolean}) {
    const [notes,setNotes]=useState(initial);
    return <TableNotes projectId="P" chapter={{number,title:'Chapter'}} label="Table notes"
      caption={number===6 ? 'Group 1' : undefined} source={{source_name:'Report.docx',source_sha256:hash}}
      notes={notes} disabled={disabled} onChange={next=>{changed(next);setNotes(next);}}/>;
  }
  const {rerender}=render(<Editor hash="original"/>);
  return {changed,refresh:(hash:string,disabled=false)=>rerender(<Editor hash={hash} disabled={disabled}/>)};
}

it('opens a lightweight entry and keeps pasted text, blank lines and soft breaks in the current group',async()=>{
  const user=userEvent.setup();
  const {changed}=field(6);
  expect(screen.getByText('Group 1')).toBeTruthy();
  expect(screen.getAllByRole('button')).toHaveLength(1);
  await user.click(button('Add note'));
  const input=screen.getByLabelText('Note');
  expect(document.activeElement).toBe(input);
  expect(changed).not.toHaveBeenCalled();
  const value='  *LLCR\n\n① Mating & Unmating\n** # ^  ';
  await user.paste(value);
  expect(changed.mock.lastCall![0][0].text).toBe(value);
  fireEvent.keyDown(input,{key:'Enter',shiftKey:true});
  expect(changed.mock.lastCall![0][0].text).toBe(value+'\n');
  expect(input).toHaveProperty('value',value+'\n');
  await user.click(button('Undo'));
  expect(changed.mock.lastCall![0]).toEqual([]);
  expect(screen.queryByRole('textbox')).toBeNull();
});

it('offers eight reusable examples without dirtying the report and inserts only the reviewed text',async()=>{
  const original={id:'old',text:'Existing note',editable:true};
  const {changed}=field(7,[original]);
  fireEvent.click(button('Note templates'));
  const dialog=within(screen.getByRole('dialog',{name:'Note templates'}));
  await waitFor(()=>expect(dialog.queryByRole('status')).toBeNull());
  expect(getChapterPatterns).toHaveBeenCalledWith('P',7);
  for (const name of ['Abbreviation','Sample allocation','Scope','Method','Deviation or cancellation',
    'Other project','Measurement','Appendix']) {
    fireEvent.click(dialog.getByText(name));
    expect(dialog.getByLabelText('Note for this report')).toBeTruthy();
  }
  const value='  * See Appendix ①\n** Check #1 & #2   ';
  fireEvent.change(dialog.getByLabelText('Note for this report'),{target:{value}});
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(button('Use wording'));
  expect(changed.mock.lastCall![0]).toEqual([original,{id:expect.stringMatching(/^local-/),text:value,editable:true}]);
  fireEvent.click(button('Undo'));
  expect(changed.mock.lastCall![0]).toEqual([original]);
});

it('fills an empty note from an explicitly chosen template and never reuses undo after a Word change',async()=>{
  const {changed,refresh}=field(3);
  fireEvent.click(button('Add note'));
  fireEvent.click(button('Note templates'));
  fireEvent.click(await screen.findByText('Abbreviation'));
  const preview=screen.getByLabelText('Note for this report');
  expect(preview).toHaveProperty('value','LLCR = Low Level Contact Resistance');
  fireEvent.click(button('Use wording'));
  expect(changed.mock.lastCall![0]).toHaveLength(1);
  expect(screen.getByLabelText('Note')).toHaveProperty('value','LLCR = Low Level Contact Resistance');
  expect(button('Undo')).toBeTruthy();
  refresh('different',true);
  expect(screen.queryByRole('button',{name:'Undo'})).toBeNull();
  expect(button('Add note').matches(':disabled')).toBe(true);
  expect(screen.getByLabelText('Note').matches(':disabled')).toBe(true);
});

it('keeps free editing available when the saved library fails',async()=>{
  vi.mocked(getChapterPatterns).mockRejectedValueOnce(new Error('offline'));
  const {changed}=field(6);
  fireEvent.click(button('Add note'));
  fireEvent.click(button('Note templates'));
  expect((await screen.findByRole('alert')).textContent).toMatch(/saved notes are unavailable/i);
  fireEvent.click(button('Cancel'));
  expect(changed).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('Note'),{target:{value:'**Manual'}});
  expect(changed.mock.lastCall![0][0].text).toBe('**Manual');
});

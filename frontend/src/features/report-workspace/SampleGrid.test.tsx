import { useState } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import type { ChapterEdit, SampleGridState } from '../../api/reportChapters';
import { SampleGrid } from './SampleGrid';
import { sampleRows, type Table } from './sampleGridModel';

const grid:SampleGridState = {
  row_ids:['r1','r2'],
  columns:[
    {id:'d',label:'Description',width:null,role:'description',hidden:false},
    {id:'p',label:'Part #',width:null,role:'part',hidden:false},
    {id:'l',label:'Lot Info.',width:null,role:'lot',hidden:false},
  ],
};
const block:Table = {
  id:'table', kind:'table', editable:true, sample_grid:grid, layout:[],
  rows:[['Description','Part #','Lot Info.'],['Header','H1','0624'],['Receptacle','R1','0926']],
  editable_cells:[[true,true,true],[true,true,true],[true,true,true]],
};
const edits = vi.fn();
function Editor({table=block}:{table?:Table}) {
  const [draft,setDraft]=useState<ChapterEdit>();
  return <SampleGrid block={table} draft={draft} differences={{'1.2':'Lot A'}} change={change=>{
    edits(change);
    setDraft({id:table.id,...change});
  }}/>;
}
const cell=(name:string)=>screen.getByLabelText(name) as HTMLTextAreaElement;
const click=(name:string)=>fireEvent.click(screen.getByRole('button',{name}));
const button=(name:string)=>screen.getByRole('button',{name});
const menu=(name:string)=>fireEvent.contextMenu(button(name));
const choose=(name:string)=>fireEvent.click(screen.getByRole('menuitem',{name}));
function rename(value:string) {
  const field=cell('Column heading');
  fireEvent.change(field,{target:{value}});
  fireEvent.keyDown(field,{key:'Enter'});
}
const last=()=>edits.mock.calls.at(-1)![0] as ChapterEdit;
afterEach(()=>{cleanup();vi.clearAllMocks();});

it('restores hidden data after row, column and label changes, preserving photo row identity',()=>{
  render(<Editor/>);
  expect(cell('Lot Info., sample 1').getAttribute('aria-description')).toContain('Lot A');
  menu('Edit Lot Info. column'); choose('Hide column');
  expect(last().rows?.[1]).toEqual(['Header','H1']);
  expect(last().sample_grid?.columns[2].values).toEqual(['0624','0926']);
  menu('Edit sample row 1'); choose('Move down');
  menu('Edit Part # column'); choose('Move left');
  fireEvent.doubleClick(button('Edit Part # column')); rename('Customer P/N');
  menu('Edit Customer P/N column'); choose('Column width…');
  fireEvent.change(screen.getByLabelText('Width (mm)'),{target:{value:'32'}});
  click('Apply');
  click('Add column'); choose('Lot Info.');
  expect(last().rows).toEqual([['Customer P/N','Description','Lot Info.'],
    ['R1','Receptacle','0926'],['H1','Header','0624']]);
  expect(last().sample_grid?.columns[0].width).toBe(32);
  expect(cell('Lot Info., sample 2').getAttribute('aria-description')).toContain('Lot A');
  expect(cell('Lot Info., sample 1').getAttribute('aria-description')).toBeNull();
  expect(sampleRows(block,last())[1]).toEqual({id:'r1',part:'H1',description:'Header',row:2,originalRow:1});
});

it('pastes and copies a quoted multiline Excel range, extending rows only when needed',()=>{
  render(<Editor/>);
  const start=cell('Description, sample 2');
  const data='"Line 1\nLine ""2"""\tR2\r\nPCB\tBoard';
  fireEvent.paste(start,{clipboardData:{getData:()=>data+'\r\n'}});
  expect(last().rows?.slice(2)).toEqual([['Line 1\nLine "2"','R2','0926'],['PCB','Board','']]);
  const setData = vi.fn();
  fireEvent.copy(start,{clipboardData:{setData}});
  expect(setData).toHaveBeenCalledWith('text/plain',data);
  fireEvent.keyDown(start,{key:'Escape'});
  fireEvent.keyDown(start,{key:'ArrowRight',shiftKey:true});
  fireEvent.copy(start,{clipboardData:{setData}});
  expect(setData).toHaveBeenLastCalledWith('text/plain','"Line 1\nLine ""2"""\tR2');
});

it('adds and removes rows and columns, with a second action before erasing populated values',()=>{
  render(<Editor/>);
  click('Add row');
  expect(last().rows).toHaveLength(4);
  menu('Edit sample row 3'); choose('Delete row');
  expect(last().rows).toHaveLength(3);
  click('Add column'); choose('Contact lubricant');
  click('Add column'); choose('Custom column'); rename('Comments');
  fireEvent.change(cell('Comments, sample 1'),{target:{value:'Review'}});
  menu('Edit Comments column'); choose('Delete column');
  expect(last().rows?.[1][4]).toBe('Review');
  click('Delete column and data');
  expect(last().rows?.[0]).toEqual(['Description','Part #','Lot Info.','Contact lubricant']);
});

it('rejects the entire paste into a protected field',()=>{
  render(<Editor table={{...block,sample_grid:{...grid,locked:'Protected Word fields'},
    editable_cells:[[true,true,true],[true,false,true],[true,true,true]]}}/>);
  fireEvent.paste(cell('Description, sample 1'),{clipboardData:{getData:()=> 'Header II\tH2'}});
  expect(screen.getByRole('alert').textContent).toContain('protected');
  expect(edits).not.toHaveBeenCalled();
  expect(screen.queryByRole('button',{name:'Add row'})).toBeNull();
});
it('selects without opening settings, opens by keyboard and protects required columns',()=>{
  render(<Editor/>);
  const heading=button('Edit Part # column');
  fireEvent.click(heading);
  expect(heading.getAttribute('aria-pressed')).toBe('true');
  expect(screen.queryByRole('menu')).toBeNull();
  fireEvent.keyDown(heading,{key:'F10',shiftKey:true});
  const menu=screen.getByRole('menu');
  expect(within(menu).queryByRole('menuitem',{name:'Hide column'})).toBeNull();
  expect(within(menu).queryByRole('menuitem',{name:'Delete column'})).toBeNull();
  fireEvent.keyDown(menu,{key:'ArrowDown'});
  expect(document.activeElement?.textContent).toBe('Insert right');
  fireEvent.keyDown(menu,{key:'Escape'});
  expect(document.activeElement).toBe(heading);
  fireEvent.doubleClick(heading);
  fireEvent.change(cell('Column heading'),{target:{value:'Cancelled'}});
  fireEvent.keyDown(cell('Column heading'),{key:'Escape'});
  expect(button('Edit Part # column')).toBeTruthy();
});

it('inserts adjacent columns, cancels a new heading, and respects hidden data when duplicating',()=>{
  render(<Editor/>);
  menu('Edit Lot Info. column'); choose('Hide column');
  menu('Edit sample row 1'); choose('Duplicate row');
  expect(last().sample_grid?.row_ids[1]).not.toBe('r1');
  expect(last().rows?.[2]).toEqual(['Header','H1']);
  expect(last().sample_grid?.columns[2].values).toEqual(['0624','0624','0926']);
  menu('Edit Part # column'); choose('Insert left'); choose('Custom column');
  fireEvent.keyDown(cell('Column heading'),{key:'Escape'});
  expect(last().rows?.[0]).toEqual(['Description','Part #']);
  menu('Edit Part # column'); choose('Insert right'); choose('Custom column'); rename('Test\nfixture');
  expect(last().rows?.[0]).toEqual(['Description','Part #','Test\nfixture']);
  menu('Edit Description column'); choose('Insert left'); choose('Lot Info.');
  expect(last().rows?.[3]).toEqual(['0926','Receptacle','R1','']);
  click('Undo table change');
  expect(last().sample_grid?.columns.find(c=>c.role==='lot')?.hidden).toBe(true);
});

it('undoes a confirmed deletion but never discards later cell edits',()=>{
  render(<Editor/>);
  menu('Edit sample row 2'); choose('Delete row');
  expect(edits).not.toHaveBeenCalled();
  click('Delete row and data');
  expect(last().sample_grid?.row_ids).toEqual(['r1']);
  click('Undo table change');
  expect(last().rows).toEqual(block.rows);
  menu('Edit sample row 1'); choose('Insert below');
  fireEvent.change(cell('Part #, sample 2'),{target:{value:'New part'}});
  expect(screen.queryByRole('button',{name:'Undo table change'})).toBeNull();
  expect(last().rows?.[2][1]).toBe('New part');
});
it('inserts Alt+Enter at the selection in cells and headings without moving or losing the caret',()=>{
  render(<Editor/>);
  const value=cell('Description, sample 1');
  value.setSelectionRange(2,4);
  fireEvent.keyDown(value,{key:'Enter',altKey:true});
  expect(value.value).toBe('He\ner');
  expect(value.selectionStart).toBe(3);
  expect(last().rows?.[1][0]).toBe('He\ner');
  fireEvent.doubleClick(button('Edit Lot Info. column'));
  const heading=cell('Column heading');
  heading.setSelectionRange(3,4);
  fireEvent.keyDown(heading,{key:'Enter',altKey:true});
  fireEvent.keyDown(heading,{key:'Enter'});
  expect(last().rows?.[0][2]).toBe('Lot\nInfo.');
});

it('rejects names conflicting with hidden columns, and handles keyboard undo and outside dismissal',()=>{
  render(<Editor/>);
  menu('Edit Lot Info. column');choose('Hide column');
  fireEvent.doubleClick(button('Edit Part # column'));rename(' lot info. ');
  expect(screen.getByRole('alert').textContent).toContain('hidden');
  expect(last().rows?.[0]).toEqual(['Description','Part #']);
  click('Add column');
  expect(screen.queryByRole('menuitem',{name:'Part #'})).toBeNull();
  fireEvent.pointerDown(document.body);
  expect(screen.queryByRole('menu')).toBeNull();
  menu('Edit sample row 1');choose('Insert above');
  fireEvent.keyDown(button('Edit sample row 1'),{key:'z',ctrlKey:true});
  expect(last().sample_grid?.row_ids).toEqual(['r1','r2']);
  expect(last().sample_grid?.columns[2].values).toEqual(['0624','0926']);
});
it('copies the selected whole row or column in visible order without hidden values',()=>{
  render(<Editor/>);
  menu('Edit Lot Info. column'); choose('Hide column');
  const setData=vi.fn();
  click('Edit sample row 2');
  fireEvent.copy(button('Edit sample row 2'),{clipboardData:{setData}});
  expect(setData).toHaveBeenLastCalledWith('text/plain','Receptacle\tR1');
  click('Edit Part # column');
  fireEvent.copy(button('Edit Part # column'),{clipboardData:{setData}});
  expect(setData).toHaveBeenLastCalledWith('text/plain','H1\r\nR1');
});

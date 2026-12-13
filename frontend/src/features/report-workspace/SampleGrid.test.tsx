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
const last=()=>edits.mock.calls.at(-1)![0] as ChapterEdit;
afterEach(()=>{cleanup();vi.clearAllMocks();});

it('restores hidden data after row, column and label changes, preserving photo row identity',()=>{
  render(<Editor/>);
  expect(cell('Lot Info., sample 1').getAttribute('aria-description')).toContain('Lot A');
  click('Columns (3)');
  fireEvent.click(screen.getByRole('checkbox',{name:'Lot Info.'}));
  expect(last().rows?.[1]).toEqual(['Header','H1']);
  expect(last().sample_grid?.columns[2].values).toEqual(['0624','0926']);
  click('Edit sample row 1'); click('Move row down');
  click('Edit Part # column'); click('Move column left');
  fireEvent.change(screen.getByLabelText('Heading'),{target:{value:'Customer P/N'}});
  fireEvent.change(screen.getByLabelText('Width (mm)'),{target:{value:'32'}});
  fireEvent.click(screen.getByRole('checkbox',{name:'Lot Info.'}));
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
  click('Edit sample row 3');click('Delete row');
  expect(last().rows).toHaveLength(3);
  click('Columns (3)');
  fireEvent.click(screen.getByRole('checkbox',{name:'Contact lubricant'}));
  fireEvent.change(screen.getByLabelText('New column name'),{target:{value:'Comments'}});
  click('Add custom column');
  fireEvent.focus(cell('Comments, sample 1'));
  fireEvent.change(cell('Comments, sample 1'),{target:{value:'Review'}});
  click('Edit Comments column');
  const options=within(screen.getByRole('group',{name:'Word columns'}));
  fireEvent.click(options.getByRole('button',{name:'Delete column'}));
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

import { useState } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import * as api from '../../api/reportChapters';
import { ReportTablesEditor } from './ReportTablesEditor';
import type { MethodCell } from './MethodTable';

vi.mock('../../api/reportChapters', () => ({
  getChapterPatterns: vi.fn().mockResolvedValue([]), inspectChapterPatterns: vi.fn(), saveChapterPattern: vi.fn(),
}));

type Table = Extract<api.ChapterBlock, {kind:'table'}>;
function table(id:string, rows:string[][]):Table {
  return {id, kind:'table', editable:true, rows, editable_cells:rows.map(row=>row.map(()=>true)), layout:[], notes:[]};
}
function sequence(id:string):Table {
  return {...table(id,[['Test Items','Test Sequence'],['','2','6a','6b'],['IR','1','3','4'],['Sample size','3+2','5','5']]),
    layout:[[{span:1, merge:'restart'}, {span:3}], [{span:1, merge:'continue'}, {span:1},{span:1},{span:1}]]};
}
function methods():Table {
  return table('methods', [['Test Items','Test Method','Condition','Requirement'],
    ['LLCR','EIA-364-23E','Dry','10 mΩ'],['DWV','EIA-364-20','1500 VDC\n60 seconds','0.1 × 10⁶ nA']]);
}
function editor(number:number, blocks:api.ChapterBlock[]) {
  const changed=vi.fn();
  function Wrapper() {
    const [edits, setEdits]=useState<Record<string,api.ChapterEdit>>({});
    const [cells, setCells]=useState<MethodCell[]>([]);
    return <ReportTablesEditor projectId="p" chapter={{id:'chapter', title:'Chapter', number, blocks}} edits={edits}
      cells={cells} change={(next, sources)=>{changed(next, sources); setEdits(next);setCells(sources);}}
      source={{source_name:'Report.docx',source_sha256:'a'.repeat(64)}}/>;
  }
  render(<Wrapper/>);
  return changed;
}

it('opens two sequence tables without editing and ties a new marked note only to its own group', () => {
  const changed=editor(4,[sequence('one'),sequence('two')]);
  const tables=screen.getAllByRole('table');
  expect(tables).toHaveLength(2);
  expect(within(tables[0]).getByRole('columnheader',{name:'Test Items'})).toHaveProperty('rowSpan',2);
  expect(within(tables[1]).getByRole('columnheader',{name:'Test Sequence'})).toHaveProperty('colSpan',3);
  expect(changed).not.toHaveBeenCalled();
  fireEvent.focus(within(tables[1]).getByDisplayValue('3+2'));
  fireEvent.click(screen.getByRole('button',{name:'Add note for Group 2'}));
  const text='3 pcs for LLCR testing and 2 pcs for IR/DWV testing.';
  fireEvent.change(screen.getByLabelText('Note for Group 2'),{target:{value:text}});
  const last=()=>changed.mock.lastCall![0];
  expect(last().one).toBeUndefined();
  expect(last().two.rows[3]).toEqual(['Sample size','3+2*','5','5']);
  expect(last().two.notes[0]).toMatchObject({text,marker:'*',links:[{row:3,column:1}]});
  fireEvent.click(screen.getByRole('button',{name:'Delete note'}));
  expect(last().two).toBeUndefined();
  fireEvent.click(screen.getByRole('button',{name:'Undo'}));
  expect(last().two.notes[0].text).toBe(text);
  expect(last().two.rows[3][1]).toBe('3+2*');
});

it('preserves multi-paragraph criteria, superscripts and soft breaks while editing one field', () => {
  const changed=editor(5,[methods()]);
  const condition=screen.getByLabelText('DWV · Condition') as HTMLTextAreaElement;
  fireEvent.change(condition,{target:{value:'1500 VDC\n61 seconds'}});
  condition.setSelectionRange(8,8);
  fireEvent.keyDown(condition,{key:'Enter',shiftKey:true});
  const row=changed.mock.lastCall![0].methods.rows[2];
  expect(row[2]).toBe('1500 VDC\u2028\n61 seconds');
  expect(row[3]).toBe('0.1 × 10⁶ nA');
});

it('only adopts the reviewed Matrix field and protects a structured cell from replacement', () => {
  const block=methods();
  block.differences=[{row:1,column:1,proposed:'EIA-364-23D'}, {row:2,column:2,proposed:'AC',protected:true}];
  const changed=editor(5,[block]);
  fireEvent.click(screen.getByRole('button',{name:/Matrix.*23D/}));
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Use Matrix'}));
  expect(changed.mock.lastCall![0].methods.rows[1][1]).toBe('EIA-364-23D');
  fireEvent.click(screen.getByRole('button',{name:/Matrix.*AC/}));
  expect(screen.queryByRole('button',{name:'Use Matrix'})).toBeNull();
});

it('keeps the first item in an implicit single-group table and skips protected cells',()=>{
  const block=table('implicit',[['Test Items','Test Sequence'],['Visual Examination','1'],['Temperature rise','2']]);
  block.editable_cells[1][0]=false;
  block.notes=undefined;
  const changed=editor(4,[block]);
  expect(screen.getAllByRole('columnheader')).toHaveLength(2);
  expect(screen.getByRole('button',{name:/Read-only.*Visual Examination/})).toBeTruthy();
  fireEvent.change(screen.getByDisplayValue('1'),{target:{value:'1, 3'}});
  expect(changed.mock.lastCall![0].implicit.rows[1]).toEqual(['Visual Examination','1, 3']);
  expect(screen.queryByRole('button',{name:'Add note'})).toBeNull();
});

it('protects a shared footnote if even one linked cell is locked and renders its paragraph only once',()=>{
  const block=sequence('a');
  block.rows[3][2]='5#';block.rows[3][3]='5#';
  block.editable_cells[3][3]=false;
  block.notes=[{id:'n',marker:'#',text:'Current note.',editable:true,links:[{row:3,column:2},{row:3,column:3}]}];
  editor(4,[block,{id:'n',kind:'paragraph',text:'# Current note.',editable:true}]);
  expect(screen.queryByDisplayValue('# Current note.')).toBeNull();
  fireEvent.focus(screen.getByLabelText('Note for Group 6a, Group 6b'));
  expect(screen.queryByRole('button',{name:'Delete note'})).toBeNull();
  expect(screen.getByRole('button',{name:'Use template'})).toBeTruthy();
});

it('keeps a wording-only difference only for the exact text and does not dismiss material differences',()=>{
  const block=methods();
  block.differences=[{row:1,column:2,proposed:'Dry.'},
    {row:2,column:2,proposed:'1500 VAC',impact:'Review the voltage type before release.'}];
  const changed=editor(5,[block]);
  fireEvent.click(screen.getByRole('button',{name:/Matrix.*Dry/}));
  fireEvent.click(screen.getByRole('button',{name:'Keep report'}));
  expect(changed.mock.lastCall![0].methods.keep).toEqual([{row:1,column:2}]);
  expect(screen.queryByRole('button',{name:/Matrix.*Dry/})).toBeNull();
  fireEvent.change(screen.getByLabelText('LLCR · Condition'),{target:{value:'Revised'}});
  expect(changed.mock.lastCall![0].methods.keep).toBeUndefined();
  fireEvent.click(screen.getByRole('button',{name:/Matrix.*edited.*Dry/i}));
  expect(screen.queryByRole('button',{name:'Keep report'})).toBeNull();
  expect(screen.getByText(/check the edited value/i)).toBeTruthy();
  fireEvent.change(screen.getByLabelText('LLCR · Condition'),{target:{value:'Dry'}});
  expect(screen.getByRole('button',{name:/Matrix.*wording.*Dry/i})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:/Matrix.*VAC/}));
  expect(screen.getByText('Review the voltage type before release.')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Keep report'})).toBeNull();
});

it('previews historical wording, applies only the selected note, undoes it and saves a separate template',async ()=>{
  const block=sequence('a');
  block.notes=[{id:'x',text:'My manual wording.',editable:true}];
  const changed=editor(4,[block]);
  fireEvent.focus(screen.getByDisplayValue('My manual wording.'));
  vi.mocked(api.inspectChapterPatterns).mockResolvedValueOnce([{chapter:4,name:'Old',text:'# 5 pcs from Group C.',
    conditions:'',source_name:'Earlier.docx',source_title:'4. Test description',source_sha256:'a'.repeat(64),
    rows:[['Old table']],layout:null}]);
  fireEvent.click(screen.getByRole('button',{name:'Use template'}));
  fireEvent.change(screen.getByLabelText('Historical Word reports'),{target:{files:[new File(['word'],'Earlier.docx')]}});
  fireEvent.click(await screen.findByRole('button',{name:/Earlier.docx/}));
  expect(changed).not.toHaveBeenCalled();
  const preview=screen.getByLabelText('Note for this report');
  expect(preview).toHaveProperty('value','# 5 pcs from Group C.');
  fireEvent.change(preview,{target:{value:'3 pcs from Group A.'}});
  fireEvent.click(screen.getByRole('button',{name:'Replace note'}));
  expect(changed.mock.lastCall![0].a.notes[0].text).toBe('3 pcs from Group A.');
  expect(changed.mock.lastCall![0].a.rows).toEqual(block.rows);
  fireEvent.click(screen.getByRole('button',{name:'Undo'}));
  expect(changed.mock.lastCall![0]).toEqual({});
  fireEvent.focus(screen.getByDisplayValue('My manual wording.'));
  fireEvent.click(screen.getByRole('button',{name:'Save as template'}));
  fireEvent.change(screen.getByLabelText('Template wording'),{target:{value:'New reusable note.'}});
  fireEvent.click(screen.getByRole('button',{name:'Save template'}));
  await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
  expect(api.saveChapterPattern).toHaveBeenCalledWith('p',expect.objectContaining({
    chapter:4,text:'New reusable note.',rows:null,source_name:'Report.docx',
  }));
  expect(changed.mock.lastCall![0]).toEqual({});
});

it('edits literal symbols in cells and multiline free notes without assigning a footnote',()=>{
  const block=sequence('a');
  const changed=editor(4,[block]);
  fireEvent.change(screen.getByDisplayValue('2'),{target:{value:'Group 1#'}});
  fireEvent.change(screen.getByDisplayValue('IR'),{target:{value:'LLCR*'}});
  fireEvent.click(screen.getByRole('button',{name:'Add note'}));
  const input=screen.getByLabelText('Note');
  expect(document.activeElement).toBe(input);
  expect(input).toHaveProperty('rows',2);
  const wording='*LLCR\n** Mating & Unmating\n# 样品分配 ①\n^ 2) use #2 *';
  fireEvent.change(input,{target:{value:wording}});
  expect(changed.mock.lastCall![0].a.rows[1][1]).toBe('Group 1#');
  expect(changed.mock.lastCall![0].a.rows[2][0]).toBe('LLCR*');
  expect(changed.mock.lastCall![0].a.notes).toEqual([{id:expect.stringMatching(/^local-/),text:wording,editable:true}]);
  expect(fireEvent.keyDown(input,{key:'z',ctrlKey:true})).toBe(true);
  expect(screen.queryByLabelText(/Note type/)).toBeNull();
});

it('keeps an empty editor out of the draft, then reorders, clears, undoes and removes free notes locally',()=>{
  const block=methods();
  block.notes=[{id:'original',text:'*LLCR',editable:true}];
  const changed=editor(5,[block]);
  fireEvent.click(screen.getByRole('button',{name:'Add note'}));
  expect(changed).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('Note 2'),{target:{value:'Other note'}});
  const contents=()=>changed.mock.lastCall![0].methods?.notes?.map((n:api.ReportTableNote)=>n.text);
  fireEvent.click(screen.getByRole('button',{name:'Move note 2 up'}));
  expect(contents()).toEqual(['Other note','*LLCR']);
  fireEvent.click(screen.getByRole('button',{name:'Undo'}));
  expect(contents()).toEqual(['*LLCR','Other note']);
  fireEvent.change(screen.getByDisplayValue('*LLCR'),{target:{value:''}});
  expect(contents()).toEqual(['Other note']);
  fireEvent.click(screen.getByRole('button',{name:'Undo'}));
  expect(contents()).toEqual(['*LLCR','Other note']);
  fireEvent.focus(screen.getByDisplayValue('Other note'));
  fireEvent.click(screen.getByRole('button',{name:'Delete note'}));
  expect(changed.mock.lastCall![0]).toEqual({});
  expect(screen.getByDisplayValue('*LLCR')).toBeTruthy();
});

it('does not allow editing, deleting or moving a protected Word note',()=>{
  const block=methods();
  block.notes=[{id:'original',text:'Rule',editable:false},{id:'manual',text:'** Details',editable:true}];
  const changed=editor(5,[block]);
  expect(screen.getByText('Rule')).toBeTruthy();
  expect(screen.queryByDisplayValue('Rule')).toBeNull();
  fireEvent.focus(screen.getByDisplayValue('** Details'));
  expect(screen.getByRole('button',{name:'Move note 2 up'})).toHaveProperty('disabled',true);
  expect(screen.getAllByRole('button',{name:/Delete note/})).toHaveLength(1);
  expect(changed).not.toHaveBeenCalled();
});

it('preserves literal prefixes while assigning a different explicit marker in only the active table',()=>{
  const block=sequence('left');
  block.notes=[{id:'manual',text:'*LLCR',editable:true}];
  const changed=editor(4,[block,sequence('right')]);
  const left=within(screen.getByRole('group',{name:'Table 1 notes'}));
  const right=within(screen.getByRole('group',{name:'Table 2 notes'}));
  fireEvent.focus(screen.getAllByDisplayValue('3+2')[0]);
  fireEvent.click(left.getByRole('button',{name:'Add note for Group 2'}));
  expect(changed).not.toHaveBeenCalled();
  fireEvent.change(left.getByLabelText('Note for Group 2'),{target:{value:'Assignment'}});
  const last=()=>changed.mock.lastCall![0];
  expect(last().left.rows[3][1]).toBe('3+2#');
  expect(last().left.notes).toMatchObject([{text:'*LLCR'},{text:'Assignment',marker:'#'}]);
  fireEvent.click(right.getByRole('button',{name:'Add note'}));
  fireEvent.change(right.getByLabelText('Note'),{target:{value:'Other table'}});
  fireEvent.click(left.getByRole('button',{name:'Undo'}));
  expect(last().left).toBeUndefined();
  expect(last().right.notes[0].text).toBe('Other table');
});

it('clears and replaces a shared footnote without losing the second link or trailing spaces',()=>{
  const block=sequence('a');
  block.rows[3][2]='5# ';block.rows[3][3]='5#';
  block.notes=[{id:'n',marker:'#',text:'Original',editable:true,links:[{row:3,column:2},{row:3,column:3}]}];
  const changed=editor(4,[block]);
  const note=screen.getByLabelText('Note for Group 6a, Group 6b');
  fireEvent.focus(note);
  fireEvent.change(note,{target:{value:''}});
  expect(changed.mock.lastCall![0].a.rows[3]).toEqual(['Sample size','3+2','5 ','5']);
  fireEvent.change(note,{target:{value:'Updated'}});
  expect(changed.mock.lastCall![0].a.rows).toEqual(block.rows);
  expect(changed.mock.lastCall![0].a.notes).toEqual([{...block.notes[0],text:'Updated'}]);
});

it('offers reuse only for the active row and copies no historical conditions or limits by default',async ()=>{
  const changed=editor(5,[methods()]);
  expect(screen.queryByRole('button',{name:/Reuse method/})).toBeNull();
  fireEvent.focus(screen.getByLabelText('LLCR · Test Method'));
  vi.mocked(api.inspectChapterPatterns).mockResolvedValueOnce([{kind:'method_table',chapter:5,name:'Methods',text:'',
    conditions:'',source_name:'Earlier.docx',source_title:'5. Methods',source_sha256:'a'.repeat(64),
    rows:[methods().rows[0],['LLCR','IEC','Wet','0.1 × 10⁶ nA']],layout:[]}]);
  fireEvent.click(screen.getByRole('button',{name:'Reuse method for LLCR'}));
  fireEvent.change(screen.getByLabelText('Word templates or reports'),{target:{files:[new File(['word'],'Earlier.docx')]}});
  fireEvent.change(await screen.findByLabelText('Source test'),{target:{value:'0'}});
  expect(screen.getByRole('button',{name:'Use selected fields'})).toHaveProperty('disabled',true);
  fireEvent.click(screen.getByRole('checkbox',{name:'Use Test Method'}));
  fireEvent.click(screen.getByRole('button',{name:'Use selected fields'}));
  expect(changed.mock.lastCall![0].methods.rows[1]).toEqual(['LLCR','IEC','Dry','10 mΩ']);
  expect(changed.mock.lastCall![1]).toHaveLength(1);
  fireEvent.focus(screen.getByLabelText('DWV · Test Method'));
  fireEvent.click(screen.getByRole('button',{name:'Reuse method for DWV'}));
  fireEvent.click(await screen.findByRole('button',{name:'All tests'}));
  expect(await screen.findByRole('option',{name:/Earlier.docx/})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Cancel'}));
  fireEvent.change(screen.getByLabelText('LLCR · Test Method'),{target:{value:'My wording'}});
  expect(changed.mock.lastCall![1]).toEqual([]);
});

it('adopts Matrix quantities without losing a linked note or restoring its deleted marker',()=>{
  const block=sequence('a');
  block.rows[3][1]='3+2*';
  block.notes=[{id:'linked',text:'Allocation.',marker:'*',links:[{row:3,column:1}],editable:true}];
  block.differences=[{row:3,column:1,proposed:'4+2*',impact:'Check the plan.'}];
  const changed=editor(4,[block]);
  fireEvent.click(screen.getByRole('button',{name:/Matrix.*4\+2\*/}));
  fireEvent.click(screen.getByRole('button',{name:'Use Matrix'}));
  expect(changed.mock.lastCall![0].a.rows[3][1]).toBe('4+2*');
  fireEvent.focus(screen.getByLabelText('Note for Group 2'));
  fireEvent.click(screen.getByRole('button',{name:'Delete note'}));
  fireEvent.change(screen.getByDisplayValue('4+2'),{target:{value:'3+2'}});
  fireEvent.click(screen.getByRole('button',{name:/Matrix.*4\+2/}));
  fireEvent.click(screen.getByRole('button',{name:'Use Matrix'}));
  expect(changed.mock.lastCall![0].a.rows[3][1]).toBe('4+2');
  expect(changed.mock.lastCall![0].a.notes).toEqual([]);
});

it('shows visible line breaks for F1519 while preserving their Word kinds after typing',()=>{
  const block=methods();
  block.rows[1]=['Insulation Resistance','USCAR-37 5.5.1','1000 VDC, 60s, mated','Initial ≥ 5 GΩ\u2028Final ≥ 1 GΩ'];
  block.rows[2]=['Temperature Rise','EIA-364-70D','Method 1, 480 A \nat steady state\u202860 °C elevated ambient temperature','ΔT ≤ 30 °C'];
  const changed=editor(5,[block]);
  expect(screen.getByLabelText('Insulation Resistance · Requirement')).toHaveProperty('value','Initial ≥ 5 GΩ\nFinal ≥ 1 GΩ');
  const input=screen.getByLabelText('Temperature Rise · Condition');
  expect(input).toHaveProperty('value','Method 1, 480 A \nat steady state\n60 °C elevated ambient temperature');
  fireEvent.change(input,{target:{value:'Method 1, 480 A \nat steady state\n60 °C elevated ambient temperature.'}});
  expect(changed.mock.lastCall![0].methods.rows[2][2]).toBe(block.rows[2][2]+'.');
});

it('displays the F0687 group header marker only once on its note',()=>{
  const block=sequence('a');
  block.rows[1][1]='1*';
  block.editable_cells[1][1]=false;
  block.notes=[{id:'note',text:'Tests cancelled.',editable:true,marker:'*',links:[{row:1,column:1}]}];
  editor(4,[block]);
  expect(screen.getByLabelText('Note for Group 1')).toBeTruthy();
  expect(screen.getByText('Group 1 *')).toBeTruthy();
  expect(screen.getByRole('button',{name:'Read-only · 1*'}).textContent?.trim()).toBe('1*');
});

it('links a group number in the last header row only and never touches the other sequence system',()=>{
  const first=sequence('first'), second=sequence('second');
  first.rows[1][1]='1*';second.rows[1][1]='1';
  first.notes=[{id:'n1',text:'First system.',editable:true,marker:'*',links:[{row:1,column:1}]}];
  const changed=editor(4,[first,second]);
  const grid=within(screen.getAllByRole('table')[1]);
  fireEvent.focus(grid.getByRole('textbox',{name:'Test Sequence'}));
  expect(screen.queryByRole('button',{name:/Add note for/})).toBeNull();
  fireEvent.focus(grid.getByRole('textbox',{name:'1'}));
  fireEvent.click(screen.getByRole('button',{name:'Add note for Group 1'}));
  const fields=screen.getAllByLabelText('Note for Group 1');
  fireEvent.change(fields[1],{target:{value:'Second system.'}});
  const latest=()=>changed.mock.lastCall![0];
  expect(latest().first).toBeUndefined();
  expect(latest().second.rows[1][1]).toBe('1*');
  expect(latest().second.notes[0]).toMatchObject({marker:'*',links:[{row:1,column:1}]});
  fireEvent.click(screen.getByRole('button',{name:'Delete note'}));
  expect(latest()).toEqual({});
  expect(screen.getByDisplayValue('First system.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Undo'}));
  expect(latest().second.rows[1][1]).toBe('1*');
  expect(latest().second.notes[0].text).toBe('Second system.');
});

it('skips a flat Test Sequence heading but accepts an alphanumeric group on a flat table',()=>{
  editor(4,[table('a',[['Test Items','Test Sequence'],['Check','1']]),
    table('b',[['Test Items','Group 6a','Group 6b'],['Check','2','3']])]);
  fireEvent.focus(screen.getByRole('textbox',{name:'Test Sequence'}));
  expect(screen.queryByRole('button',{name:/Add note for/})).toBeNull();
  fireEvent.focus(screen.getByRole('textbox',{name:'Group 6a'}));
  fireEvent.click(screen.getByRole('button',{name:'Add note for Group 6a'}));
  expect(screen.getByLabelText('Note for Group 6a')).toBeTruthy();
});

it('preserves Chapter 5 footnotes through Matrix adoption and does not recreate deleted markers',()=>{
  const first=methods(), second=methods();
  second.id='second';
  second.rows[1][1]+='^';
  second.notes=[{id:'abc',text:'Scope of this procedure.',editable:true,marker:'^',links:[{row:1,column:1}]}];
  second.differences=[{row:1,column:1,proposed:'EIA-364-23D^'}];
  const changed=editor(5,[first,second]);
  const adopt=()=>{
    fireEvent.click(screen.getByRole('button',{name:/Matrix.*23D/}));
    fireEvent.click(screen.getByRole('button',{name:'Use Matrix'}));
  };
  adopt();
  expect(changed.mock.lastCall![0].second.rows[1][1]).toBe('EIA-364-23D^');
  expect(changed.mock.lastCall![0].methods).toBeUndefined();
  fireEvent.focus(screen.getByDisplayValue('Scope of this procedure.'));
  fireEvent.click(screen.getByRole('button',{name:'Delete note'}));
  fireEvent.change(screen.getAllByLabelText('LLCR · Test Method')[1],{target:{value:'Changed'}});
  adopt();
  expect(changed.mock.lastCall![0].second.rows[1][1]).toBe('EIA-364-23D');
  expect(changed.mock.lastCall![0].second.notes).toEqual([]);
});

it('prevents historical reuse over a linked field and skips unsafe or marked sources field by field',async()=>{
  const block=methods();
  block.rows[1][1]+='*';
  block.notes=[{id:'abc',text:'Current procedure.',editable:true,marker:'*',links:[{row:1,column:1}]}];
  const changed=editor(5,[block]);
  vi.mocked(api.inspectChapterPatterns).mockResolvedValueOnce([{kind:'method_table',chapter:5,name:'Methods',text:'',
    conditions:'',source_name:'Other.docx',source_title:'5. Methods',source_sha256:'a'.repeat(64),
    rows:[methods().rows[0],['LLCR','IEC','Wet#',''],['LLCR','EIA','After cycle*','Earlier limit^^'],
      ['LLCR','IEC','Contact #2','Other limit*']],layout:[]}]);
  fireEvent.focus(screen.getByLabelText('LLCR · Condition'));
  fireEvent.click(screen.getByRole('button',{name:'Reuse method for LLCR'}));
  fireEvent.change(screen.getByLabelText('Word templates or reports'),{target:{files:[new File(['word'],'Other.docx')]}});
  const source=await screen.findByLabelText('Source test');
  for (const value of ['0','1']) {
    fireEvent.change(source,{target:{value}});
    for (const box of screen.getAllByRole('checkbox')) expect(box).toHaveProperty('disabled',true);
    expect(screen.getByRole('button',{name:'Use selected fields'})).toHaveProperty('disabled',true);
  }
  fireEvent.change(source,{target:{value:'2'}});
  fireEvent.click(screen.getByRole('checkbox',{name:'Use Condition'}));
  fireEvent.click(screen.getByRole('button',{name:'Use selected fields'}));
  expect(changed.mock.lastCall![0].methods.rows[1]).toEqual(['LLCR','EIA-364-23E*','Contact #2','10 mΩ']);
});

it('keeps the Matrix proposal out of the table until opened and distinguishes technical differences',()=>{
  const block=methods();
  block.differences=[{row:1,column:1,proposed:'EIA-364-23D',impact:'Review the method before release.'},
    {row:1,column:2,proposed:'Dry.'}];
  const changed=editor(5,[block]);
  expect(screen.queryByText(/23D/)).toBeNull();
  expect(screen.queryByText(/Dry\./)).toBeNull();
  const diff=screen.getByRole('button',{name:/Matrix.*technical.*23D/i});
  expect(screen.getByRole('button',{name:/Matrix.*wording.*Dry/i})).toBeTruthy();
  fireEvent.click(diff);
  expect(screen.getByText(/23D/)).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Keep report'})).toBeNull();
  fireEvent.keyDown(diff,{key:'Escape'});
  expect(screen.queryByText(/23D/)).toBeNull();
  expect(changed).not.toHaveBeenCalled();
});

it('explains one protected table once and gives local read-only feedback only on demand',()=>{
  const revisions=methods();
  revisions.editable=false;
  revisions.editable_cells=revisions.rows.map(row=>row.map(()=>false));
  revisions.protection=revisions.rows.map(row=>row.map(()=>'revision'));
  const partial={...methods(),id:'partial'};
  partial.editable_cells[2][3]=false;
  partial.protection=[[],[],[null,null,null,'symbol']];
  const changed=editor(5,[revisions,partial]);
  expect(screen.getAllByText(/tracked changes/i)).toHaveLength(1);
  expect(screen.queryByText(/Word symbol/)).toBeNull();
  const locked=screen.getByRole('button',{name:/read-only.*DWV.*Requirement/i});
  expect(locked.title).toMatch(/Word symbol/);
  fireEvent.click(locked);
  expect(screen.getByText(/Word symbol/)).toBeTruthy();
  fireEvent.keyDown(locked,{key:'Escape'});
  expect(screen.queryByText(/Word symbol/)).toBeNull();
  expect(changed).not.toHaveBeenCalled();
});

it('ranks exact and complete aliases, searches all sources, resets selection and retains the actual source row',async()=>{
  const block=methods();
  block.method_aliases=[['LLCR','Low-level contact resistance']];
  vi.mocked(api.getChapterPatterns).mockResolvedValueOnce([{kind:'method_table',chapter:5,name:'Methods',text:'',
    conditions:'',source_name:'Other.docx',source_title:'5. Methods',source_sha256:'b'.repeat(64),
    rows:[block.rows[0],['LLCR Power','IEC','Hot','3 mΩ'],['Low-level contact resistance','EIA','Wet','8 mΩ'],
      ['LLCR','EIA-364-23D','20 mV','2 mΩ'],['IR','Test B','500 VDC','12 GΩ'],
      ['DWV','EIA-364-20F','1000 VDC','No arc']],layout:[]}]);
  const changed=editor(5,[block]);
  fireEvent.focus(screen.getByLabelText('LLCR · Condition'));
  fireEvent.click(screen.getByRole('button',{name:'Reuse method for LLCR'}));
  const source=await screen.findByLabelText('Source test') as HTMLSelectElement;
  expect([...source.options].map(o=>o.text.split(' · ')[0])).toEqual(['LLCR','Low-level contact resistance']);
  expect(screen.getByText('EIA-364-23D')).toBeTruthy();
  expect(screen.queryByRole('checkbox',{checked:true})).toBeNull();
  fireEvent.click(screen.getByRole('checkbox',{name:'Use Condition'}));
  const search=screen.getByRole('searchbox',{name:'Search methods'});
  fireEvent.change(search,{target:{value:'other 500 vdc'}});
  expect(screen.getByText('12 GΩ')).toBeTruthy();
  expect(screen.queryByRole('checkbox',{checked:true})).toBeNull();
  expect(screen.getByRole('button',{name:'Use selected fields'})).toHaveProperty('disabled',true);
  fireEvent.change(search,{target:{value:'EIA-364-20'}});
  expect([...source.options].map(o=>o.text.split(' · ')[0])).toEqual(['DWV']);
  expect(screen.getByText('No arc')).toBeTruthy();
  fireEvent.change(search,{target:{value:'not found'}});
  expect(screen.queryByText('12 GΩ')).toBeNull();
  fireEvent.change(search,{target:{value:''}});
  fireEvent.change(screen.getByLabelText('Source test'),{target:{value:'1'}});
  fireEvent.click(screen.getByRole('checkbox',{name:'Use Condition'}));
  fireEvent.click(screen.getByRole('button',{name:'Use selected fields'}));
  expect(changed.mock.lastCall![0].methods.rows[1]).toEqual(['LLCR','EIA-364-23E','Wet','10 mΩ']);
  expect(changed.mock.lastCall![1][0].origin.source_row).toBe(2);
});

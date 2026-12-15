import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import '../../api/runtime.testHelpers';
import { previewWording, saveWording, type WordingContext } from '../../api/reportWording';
import { SaveWording } from './SaveWording';

vi.mock('../../api/reportWording', async()=>({
  ...await vi.importActual<typeof import('../../api/reportWording')>('../../api/reportWording'),
  previewWording: vi.fn(), saveWording: vi.fn(),
}));
beforeEach(()=>{
  vi.mocked(saveWording).mockImplementation(async (_,input)=>({...input,id:'saved'}));
});
afterEach(()=>{ cleanup(); vi.resetAllMocks(); });

function show(chapter:number, context:WordingContext, wording:string) {
  vi.mocked(previewWording).mockImplementation(async (_,request)=>({
    name:'My wording', scenario:request.scenario, warnings:[],
    text:request.text === 'Current text' ? wording : request.text,
  }));
  render(<SaveWording projectId="current" chapter={chapter} context={context} text="Current text"
    close={vi.fn()} saved={vi.fn()}/>);
}

it('shows green field labels directly in the Purpose editor and preserves their identities when editing', async()=>{
  show(1,{origin:'manual',scenario:'qualification',templates:[],values:{product:'B24',specification:'GS-B'}},
    'Check {{product}} to {{specification}}.');
  const field = await screen.findByRole('textbox',{name:'Wording'});
  await waitFor(()=>expect(field).toHaveProperty('value','Check [Product] to [Specification].'));
  expect(screen.getByText('[Specification]').tagName).toBe('MARK');
  expect(screen.queryByRole('button',{name:'Advanced options'})).toBeNull();
  fireEvent.change(field,{target:{value:'Verify [Product] to [Specification].'}});
  const save = screen.getByRole('button',{name:'Save template'});
  await waitFor(()=>expect(save).toHaveProperty('disabled',false));
  fireEvent.click(save);
  await waitFor(()=>expect(saveWording).toHaveBeenCalledWith('current',{
    chapter:1, auto_name:true, name:'My wording', scenario:'auto', text:'Verify {{product}} to {{specification}}.',
  }));
});

it('uses the last preview name even when resuming a Purpose draft with a blank legacy name', async()=>{
  const saved = vi.fn();
  const context:WordingContext={origin:'manual',scenario:'custom',templates:[],values:{}};
  vi.mocked(previewWording).mockImplementation(async (_,input)=>({
    name:input.text==='Initial.' ? 'Other wording' : 'Specified section', scenario:'custom',
    warnings:[],text:input.text,
  }));
  render(<SaveWording projectId="current" chapter={1} context={context} text="Initial."
    draft={{request:{text:'Initial.',scenario:'custom'},previous:[],name:' '}}
    close={vi.fn()} saved={saved}/>);
  const save = screen.getByRole('button',{name:'Save template'});
  await waitFor(()=>expect(save).toHaveProperty('disabled',false));
  fireEvent.change(screen.getByLabelText('Wording'),{target:{value:'See section.'}});
  expect(save).toHaveProperty('disabled',true);
  await waitFor(()=>expect(save).toHaveProperty('disabled',false));
  fireEvent.click(save);
  await waitFor(()=>expect(saved).toHaveBeenCalledWith('Template saved with 1 paragraph.',{
    id:'saved', chapter:1, auto_name:true, name:'Specified section', scenario:'custom', text:'See section.',
  }));
});

it('saves a fixed Conclusions sentence with no variables or condition prompts',async()=>{
  const text = 'The samples successfully completed the tested items and met the specified requirements.';
  show(2,{origin:'manual',scenario:'custom',templates:[],values:{}},text);
  const save = screen.getByRole('button',{name:'Save template'});
  await waitFor(()=>expect(save).toHaveProperty('disabled',false));
  expect(screen.getByRole('textbox',{name:'Wording'})).toHaveProperty('value',text);
  expect(screen.queryByRole('combobox',{name:'Requires'})).toBeNull();
  expect(screen.queryByRole('textbox',{name:'Name'})).toBeNull();
  fireEvent.click(save);
  await waitFor(()=>expect(saveWording).toHaveBeenCalledWith('current',{
    chapter:2,auto_name:true,name:'My wording',scenario:'auto',text,
  }));
});

it('marks an entire measured rise for reuse without offering an unrestricted evidence statement',async()=>{
  show(2,{origin:'manual',scenario:'custom',templates:[],values:{}},'A rise of ≤52.1 °C.');
  const field=screen.getByRole('textbox',{name:'Wording'}) as HTMLTextAreaElement;
  await waitFor(()=>expect(field.value).toBe('A rise of ≤52.1 °C.'));
  field.focus();
  field.setSelectionRange(10,18);
  fireEvent.select(field);
  const picker=screen.getByRole('combobox',{name:'Set replacement field'});
  expect(screen.queryByRole('option',{name:'Evidence statement'})).toBeNull();
  fireEvent.change(picker,{target:{value:'max_rise'}});
  expect(screen.getByText('[Maximum rise]').tagName).toBe('MARK');
  const save=screen.getByRole('button',{name:'Save template'});
  await waitFor(()=>expect(save).toHaveProperty('disabled',false));
  fireEvent.click(save);
  await waitFor(()=>expect(saveWording).toHaveBeenCalledWith('current',expect.objectContaining({
    chapter:2,text:'A rise of {{max_rise}}.',
  })));
});

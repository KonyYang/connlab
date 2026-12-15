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
    close={vi.fn()} saved={vi.fn()} useExisting={vi.fn()}/>);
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
    close={vi.fn()} saved={saved} useExisting={vi.fn()}/>);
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

it('retains the existing evidence-specific options for the Conclusions panel',async()=>{
  show(2,{origin:'manual',scenario:'all_pass',templates:[],values:{statement:'Reviewed outcome'}},'{{statement}}.');
  expect(await screen.findByRole('combobox',{name:'Requires'})).toHaveProperty('value','all_pass');
  expect(screen.getByRole('textbox',{name:'Name'})).toHaveProperty('value','My wording');
  expect(screen.getByText('Entire Conclusions')).toBeTruthy();
  expect(screen.getByText('Reviewed outcome')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Advanced options'})).toBeNull();
});

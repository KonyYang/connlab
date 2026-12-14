import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import '../../api/runtime.testHelpers';
import { previewWording, saveWording, type WordingContext } from '../../api/reportWording';
import { SaveWording } from './SaveWording';

vi.mock('../../api/reportWording', async()=>({
  ...await vi.importActual<typeof import('../../api/reportWording')>('../../api/reportWording'),
  previewWording: vi.fn(), saveWording: vi.fn(),
}));
afterEach(()=>{ cleanup(); vi.resetAllMocks(); });

function show(chapter:number, context:WordingContext, wording:string) {
  vi.mocked(previewWording).mockImplementation(async (_,request)=>({
    name:'My wording', scenario:request.scenario, warnings:[],
    text:request.text === 'Current text' ? wording : request.text,
  }));
  render(<SaveWording projectId="current" chapter={chapter} context={context} text="Current text"
    close={vi.fn()} saved={vi.fn()} useExisting={vi.fn()}/>);
}

it('starts with a compact Purpose preview and keeps variable identities through readable template edits', async()=>{
  show(1,{origin:'manual',scenario:'qualification',templates:[],
    values:{product:'B24',specification:'Unconfirmed source'},draft_values:{product:'B24'}},
  'Check {{product}} to {{specification}}.');
  const advanced = await screen.findByRole('button',{name:'Advanced options'});
  expect(screen.queryByRole('combobox')).toBeNull();
  expect(screen.queryByRole('button',{name:'Exclude selection'})).toBeNull();
  expect(screen.getByLabelText('Reusable wording').textContent).toBe('Check Product to Specification.');
  fireEvent.click(advanced);
  expect(screen.getByText('Unavailable in this project')).toBeTruthy();
  expect(screen.queryByText('Unconfirmed source')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Edit wording'}));
  const field = screen.getByRole('textbox',{name:'Edit reusable wording'});
  expect(field).toHaveProperty('value','Check [Product] to [Specification].');
  fireEvent.change(field,{target:{value:'Verify [Product] to [Specification].'}});
  const save = screen.getByRole('button',{name:'Save template'});
  await waitFor(()=>expect(save).toHaveProperty('disabled',false));
  fireEvent.click(save);
  await waitFor(()=>expect(saveWording).toHaveBeenCalledWith('current',{
    chapter:1, name:'My wording', scenario:'qualification', text:'Verify {{product}} to {{specification}}.',
  }));
});

it('retains the existing evidence-specific options for the Conclusions panel',async()=>{
  show(2,{origin:'manual',scenario:'all_pass',templates:[],values:{statement:'Reviewed outcome'}},'{{statement}}.');
  expect(await screen.findByRole('combobox',{name:'Requires'})).toHaveProperty('value','all_pass');
  expect(screen.getByText('Entire Conclusions')).toBeTruthy();
  expect(screen.getByText('Reviewed outcome')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Advanced options'})).toBeNull();
});

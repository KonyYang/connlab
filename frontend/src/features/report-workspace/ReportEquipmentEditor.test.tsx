import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../../api/runtime.testHelpers';
import { getReportEquipmentSeed, inspectReportEquipmentIds, updateWorkingCopyEquipment, type EquipmentCandidate, type ReportAuthoringState } from '../../api/reportAuthoring';
import type { ReportChapter } from '../../api/reportChapters';
import { confirmEquipmentReplacement, retainedEquipmentPreview, finishEquipmentDraftImport, readEquipmentDraftForTemplate, ReportEquipmentEditor } from './ReportEquipmentEditor';
import { runtimeLocalStorage } from '../../runtimeEnvironment';
import { PreviewContext, type PreviewInputs } from './previewInputs';

vi.mock('../../api/reportAuthoring', () => ({
  getReportEquipmentSeed: vi.fn(),
  inspectReportEquipmentIds: vi.fn(),
  updateWorkingCopyEquipment: vi.fn(),
}));

const state = {
  project_id: 'test-project',
  revision: 3,
  sources: [],
  outputs: [{ output_id: 'before', base_source_id: 'base', operation: 'prepare_base', artifact: { sha256: 'before-hash' } }],
} as unknown as ReportAuthoringState;

const chapter: ReportChapter = {
  id: 'chapter-7',
  title: '7. Equipment',
  number: 7,
  blocks: [{
    id: 'equipment-table', kind: 'table', editable: true, layout: [], editable_cells: [],
    rows: [
      ['Item', 'Manufacturer', 'ID Number', 'Last Cal.', 'Cal. Due'],
      ['Force gauge', 'Mark-10', 'DG-Q-0286', '25/Nov/2025', '25/Nov/2026'],
    ],
  }],
};

function panel(overrides: Partial<React.ComponentProps<typeof ReportEquipmentEditor>> = {}) {
  const props = {
    projectId: state.project_id, state, chapter, disabled: false, beginOperation: () => vi.fn(),
    onChanged: vi.fn(), onDirtyChange: vi.fn(), ...overrides,
  };
  return { ...render(<ReportEquipmentEditor {...props} />), props };
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  vi.mocked(getReportEquipmentSeed).mockResolvedValue({ ids: [] });
  vi.mocked(inspectReportEquipmentIds).mockResolvedValue({ ids: [] });
  vi.mocked(updateWorkingCopyEquipment).mockResolvedValue(state);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function importEquipment() {
  const file = new File(['document'], 'EquipmentID.docx');
  fireEvent.change(screen.getByLabelText('EquipmentID document'), { target: { files: [file] } });
  return file;
}

function enteredIds() {
  return screen.getAllByRole('textbox').map(input => (input as HTMLInputElement).value);
}

describe('Chapter 7 equipment editor', () => {
  it('projects reviewed catalog changes for unchanged IDs only while selected', async () => {
    const input: PreviewInputs = { onActiveChange: vi.fn() };
    const digest = 'e'.repeat(64);
    vi.mocked(getReportEquipmentSeed).mockResolvedValue({ ids: ['DG-Q-0286'], catalog_sha256: digest, candidates: [],
      changes: [{ id: 'DG-Q-0286', category: 'Force', fields: ['Force gauge', 'Mark-10', 'DG-Q-0286',
        '26/Nov/2026', '26/Nov/2027'], notice: '', can_replace: true }] });
    render(<PreviewContext.Provider value={input}>
      <ReportEquipmentEditor projectId={state.project_id} state={state} chapter={chapter} disabled={false}
        beginOperation={() => vi.fn()} onChanged={vi.fn()} onDirtyChange={vi.fn()} />
    </PreviewContext.Provider>);
    fireEvent.click(screen.getByRole('button', {name: 'Check equipment'}));
    const choice = await screen.findByRole('checkbox', {name: /Use verified catalog changes/});
    const capture = () => input.chapter?.(new AbortController().signal);
    expect(capture()).toBeUndefined();
    fireEvent.click(choice);
    expect(capture()).toMatchObject({kind:'equipment', request:{report_ids:['DG-Q-0286'],
      replace_reviewed:true, catalog_sha256:digest}});
    fireEvent.click(choice);
    expect(capture()).toBeUndefined();
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
  });

  it('keeps Matrix suggestions separate until requested and applies the reviewed catalog once', async () => {
    const original = chapter.blocks[0];
    if (original.kind !== 'table') throw new Error('Equipment table required');
    const preview = {
      ids: [], catalog_sha256: 'f'.repeat(64), period: '08/Dec/2026 to 14/Dec/2026',
      candidates: [
        { id: 'DG-L-0002', category: 'Microscope', fields: ['Stereo Microscope', 'Nikon', 'DG-L-0002', 'Not calibrated', 'Not applicable'], notice: '' },
        { id: 'DG-Q-0190', category: 'Thermal shock chamber', fields: ['Thermal shock chamber', 'Votsch', 'DG-Q-0190', '29-Dec-2025', '28-Dec-2026'], notice: '' },
      ],
    };
    vi.mocked(getReportEquipmentSeed).mockResolvedValue(preview);
    panel({ chapter: { ...chapter, blocks: [{ ...original, rows: [original.rows[0]] }] } });
    const add = await screen.findByRole('button', { name: /Add suggested/ });
    expect(screen.queryAllByRole('textbox')).toHaveLength(0);
    fireEvent.click(add);
    expect(enteredIds()).toEqual(['DG-L-0002', 'DG-Q-0190']);
    expect(screen.getByText('Votsch')).toBeTruthy();
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Update equipment info' }));
    expect(updateWorkingCopyEquipment).toHaveBeenCalledExactlyOnceWith('test-project', {
      expected_revision: 3, expected_sha256: 'before-hash',
    }, { reportIds: ['DG-L-0002', 'DG-Q-0190'], catalogSha256: preview.catalog_sha256 });
    expect(await screen.findByText('Equipment information updated.')).toBeTruthy();
  });

  it('offers multiple meters for individual choice without selecting all alternatives', async () => {
    const original = chapter.blocks[0];
    if (original.kind !== 'table') throw new Error('Equipment table required');
    const preview = {
      ids: [], candidates: ['DG-Q-0001', 'DG-Q-0002'].map(id => ({
        id, category: 'Microscope', fields: ['Digital Microscope', 'Brand', id, '2026-01-01', '2026-12-31'], notice: '',
      })),
    };
    vi.mocked(getReportEquipmentSeed).mockResolvedValue(preview);
    panel({ chapter: { ...chapter, blocks: [{ ...original, rows: [original.rows[0]] }] } });
    const pick = await screen.findByRole('button', { name: /DG-Q-0002/ });
    expect(screen.queryByRole('button', { name: /Add suggested/ })).toBeNull();
    fireEvent.click(pick);
    expect(enteredIds()).toEqual(['DG-Q-0002']);
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
  });

  it('fills a new ID-only row and uses the entire chosen list for an explicit update', async () => {
    const { props } = panel();
    expect(screen.queryByRole('columnheader', { name: 'Status' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Add equipment' }));
    const next = screen.getByRole('textbox', { name: 'Equipment ID, row 2' });
    expect(document.activeElement).toBe(next);
    fireEvent.change(next, { target: { value: 'q-0148' } });
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
    expect(props.onDirtyChange).toHaveBeenLastCalledWith(true, true, expect.any(String));
    fireEvent.click(screen.getByRole('button', { name: 'Update equipment info' }));
    await waitFor(() => expect(props.onChanged).toHaveBeenCalledWith(state));
    expect(updateWorkingCopyEquipment).toHaveBeenCalledWith('test-project', {
      expected_revision: 3, expected_sha256: 'before-hash',
    }, { reportIds: ['DG-Q-0286', 'DG-Q-0148'] });
  });

  it('does not replace the focused ID input when a formatting error appears or clears', () => {
    panel();
    fireEvent.click(screen.getByRole('button', { name: 'Add equipment' }));
    const input = screen.getByRole('textbox', { name: 'Equipment ID, row 2' });
    fireEvent.change(input, { target: { value: 'D' } });
    expect(document.activeElement).toBe(input);
    expect(input.getAttribute('aria-invalid')).toBe('true');
    expect(screen.getByRole('button', { name: 'Update equipment info' })).toHaveProperty('disabled', true);
    fireEvent.change(input, { target: { value: 'DG-Q-0148' } });
    expect(document.activeElement).toBe(input);
    expect(input.getAttribute('aria-invalid')).toBe('false');
  });

  it('replaces the current list with confirmed, ordered unique file IDs and restores it after reopening', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    vi.mocked(inspectReportEquipmentIds).mockResolvedValue({ ids: ['L-0123', 'DG-L-0123', 'DG-Q-0148'] });
    const first = panel();
    fireEvent.click(screen.getByRole('button', { name: 'Add equipment' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Equipment ID, row 2' }), { target: { value: 'unfinished' } });
    const file = importEquipment();
    await screen.findByDisplayValue('DG-L-0123');
    expect(inspectReportEquipmentIds).toHaveBeenCalledWith('test-project', file);
    expect(confirm).toHaveBeenCalledExactlyOnceWith(expect.stringMatching(/Replace the 2 current equipment IDs with 2 imported equipment IDs/));
    expect(enteredIds()).toEqual(['DG-L-0123', 'DG-Q-0148']);
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
    first.unmount();

    panel();
    expect(enteredIds()).toEqual(['DG-L-0123', 'DG-Q-0148']);
    fireEvent.click(screen.getByRole('button', { name: 'Add equipment' }));
    const added = screen.getByRole('textbox', { name: 'Equipment ID, row 3' });
    expect(document.activeElement).toBe(added);
    fireEvent.change(added, { target: { value: 'Q-9999' } });
    expect(screen.getByRole('textbox', { name: 'Equipment ID, row 1' })).toHaveProperty('value', 'DG-L-0123');
  });

  it('releases the report operation after the user cancels file replacement', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const release = vi.fn();
    const begin = vi.fn(() => release);
    let finish!: (value: { ids: string[] }) => void;
    vi.mocked(inspectReportEquipmentIds).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    panel({ beginOperation: begin });
    importEquipment();
    expect(begin).toHaveBeenCalledOnce();
    expect(screen.getByRole('button', { name: 'Add equipment' })).toHaveProperty('disabled', true);
    expect(release).not.toHaveBeenCalled();
    finish({ ids: ['DG-L-0123'] });
    await waitFor(() => expect(release).toHaveBeenCalledOnce());
    expect(confirm).toHaveBeenCalledOnce();
    expect(enteredIds()).toEqual(['DG-Q-0286']);
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
  });

  it('imports the canonical file IDs without confirmation when the current list is empty', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const original = chapter.blocks[0];
    if (original.kind !== 'table') throw new Error('Equipment table required');
    vi.mocked(inspectReportEquipmentIds).mockResolvedValue({ ids: ['l-0123', 'DG-L-0123', 'bad', 'DG-Q-0148'] });
    panel({ chapter: { ...chapter, blocks: [{ ...original, rows: [original.rows[0]] }] } });
    await waitFor(() => expect(screen.getByRole('button', { name: /Import EquipmentID/ })).toHaveProperty('disabled', false));
    importEquipment();
    await screen.findByDisplayValue('DG-L-0123');
    expect(enteredIds()).toEqual(['DG-L-0123', 'DG-Q-0148']);
    expect(confirm).not.toHaveBeenCalled();
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
  });

  it('skips confirmation for the same normalized file selection and leaves pasted IDs appended', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const release = vi.fn();
    vi.mocked(inspectReportEquipmentIds).mockResolvedValue({ ids: ['q-0286', 'DG-Q-0286'] });
    panel({ beginOperation: () => release });
    importEquipment();
    await waitFor(() => expect(release).toHaveBeenCalledOnce());
    expect(enteredIds()).toEqual(['DG-Q-0286']);
    fireEvent.paste(screen.getByRole('textbox', { name: 'Equipment ID, row 1' }), {
      clipboardData: { getData: () => 'Q-0286\nL-0123\nDG-L-0123\nDG-Q-0148' },
    });
    expect(enteredIds()).toEqual(['DG-Q-0286', 'DG-L-0123', 'DG-Q-0148']);
    expect(confirm).not.toHaveBeenCalled();
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
  });

  it('can replace duplicate current rows with a single imported ID', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    vi.mocked(inspectReportEquipmentIds).mockResolvedValue({ ids: ['q-0286', 'DG-Q-0286'] });
    panel();
    fireEvent.click(screen.getByRole('button', { name: 'Add equipment' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Equipment ID, row 2' }), { target: { value: 'q-0286' } });
    importEquipment();
    await waitFor(() => expect(enteredIds()).toEqual(['DG-Q-0286']));
    expect(confirm).toHaveBeenCalledOnce();
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
  });

  it('keeps both drafts when another window edits the selection during confirmation', async () => {
    panel();
    fireEvent.change(screen.getByRole('textbox', { name: 'Equipment ID, row 1' }), { target: { value: 'DG-Q-0148' } });
    const capture = readEquipmentDraftForTemplate(state.project_id, state)!;
    vi.spyOn(window, 'confirm').mockImplementation(() => {
      runtimeLocalStorage.setItem(capture.key, JSON.stringify({
        target: capture.target, rows: [{ ...capture.rows[0], id: 'DG-L-0123' }], edited: true,
      }));
      return true;
    });
    vi.mocked(inspectReportEquipmentIds).mockResolvedValue({ ids: ['DG-Q-0277'] });
    importEquipment();
    expect((await screen.findByRole('alert')).textContent).toMatch(/draft changed in another window/i);
    expect(enteredIds()).toEqual(['DG-Q-0148']);
    expect(readEquipmentDraftForTemplate(state.project_id, state)?.rows[0].id).toBe('DG-L-0123');
  });

  it.each([
    { reply: { ids: ['', 'bad'] }, message: /no valid equipment IDs/i },
    { fault: new Error('The Word file could not be read.'), message: /could not be read/i },
  ])('keeps the current equipment IDs when a file import has no usable list', async ({ reply, fault, message }) => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    if (reply) vi.mocked(inspectReportEquipmentIds).mockResolvedValueOnce(reply);
    else vi.mocked(inspectReportEquipmentIds).mockRejectedValueOnce(fault);
    panel();
    importEquipment();
    expect((await screen.findByRole('alert')).textContent).toMatch(message);
    expect(enteredIds()).toEqual(['DG-Q-0286']);
    expect(confirm).not.toHaveBeenCalled();
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
  });

  it('applies an explicitly emptied initial list without rereading project IDs', async () => {
    vi.mocked(getReportEquipmentSeed).mockResolvedValue({ ids: ['DG-Q-0286'] });
    const original = chapter.blocks[0];
    if (original.kind !== 'table') throw new Error('Equipment table required');
    panel({ chapter: { ...chapter, blocks: [{ ...original, rows: [original.rows[0]] }] } });
    await screen.findByDisplayValue('DG-Q-0286');
    fireEvent.click(screen.getByRole('button', { name: 'Remove equipment, row 1' }));
    fireEvent.click(screen.getByRole('button', { name: 'Update equipment info' }));
    await waitFor(() => expect(updateWorkingCopyEquipment).toHaveBeenCalledWith('test-project', {
      expected_revision: 3, expected_sha256: 'before-hash',
    }, { reportIds: [] }));
  });

  it('requires reconfirming draft IDs when the active Word output changes', async () => {
    const { props, rerender } = panel();
    fireEvent.change(screen.getByRole('textbox', { name: 'Equipment ID, row 1' }), { target: { value: 'DG-Q-0148' } });
    const changedState = {
      ...state, revision: 4, outputs: [{ ...state.outputs[0], output_id: 'after', artifact: { sha256: 'after-hash' } }],
    };
    rerender(<ReportEquipmentEditor {...props} state={changedState} />);
    expect(screen.getByRole('alert').textContent).toContain('The report changed.');
    expect(screen.getByRole('button', { name: 'Update equipment info' })).toHaveProperty('disabled', true);
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Use earlier IDs' }));
    fireEvent.click(screen.getByRole('button', { name: 'Update equipment info' }));
    await waitFor(() => expect(updateWorkingCopyEquipment).toHaveBeenCalledWith('test-project', {
      expected_revision: 4, expected_sha256: 'after-hash',
    }, { reportIds: ['DG-Q-0148'] }));
  });

  it('keeps a captured equipment draft with the imported report when no historical IDs replace it', () => {
    const { unmount } = panel();
    fireEvent.change(screen.getByRole('textbox', { name: 'Equipment ID, row 1' }), { target: { value: 'DG-Q-0148' } });
    const capture = readEquipmentDraftForTemplate(state.project_id, state);
    const importedState = {
      ...state, revision: 4, outputs: [{ ...state.outputs[0], output_id: 'imported', artifact: { sha256: 'imported-hash' } }],
    };
    expect(capture?.rows.map(row => row.id)).toEqual(['DG-Q-0148']);
    expect(readEquipmentDraftForTemplate(state.project_id, importedState)).toBeNull();
    unmount();
    finishEquipmentDraftImport(state.project_id, capture, importedState, false);
    panel({ state: importedState });
    expect(enteredIds()).toEqual(['DG-Q-0148']);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('clears only the captured draft on confirmed historical replacement and retains newer edits', () => {
    const { unmount } = panel();
    const input = screen.getByRole('textbox', { name: 'Equipment ID, row 1' });
    fireEvent.change(input, { target: { value: 'DG-Q-0148' } });
    const earlier = readEquipmentDraftForTemplate(state.project_id, state);
    fireEvent.change(input, { target: { value: 'DG-L-0123' } });
    const later = readEquipmentDraftForTemplate(state.project_id, state);
    const importedState = {
      ...state, revision: 4, outputs: [{ ...state.outputs[0], output_id: 'imported', artifact: { sha256: 'imported-hash' } }],
    };
    unmount();
    finishEquipmentDraftImport(state.project_id, earlier, importedState, true);
    expect(readEquipmentDraftForTemplate(state.project_id, state)?.rows.map(row => row.id)).toEqual(['DG-L-0123']);
    finishEquipmentDraftImport(state.project_id, later, importedState, true);
    expect(readEquipmentDraftForTemplate(state.project_id, state)).toBeNull();
  });

  it('does not recover untouched blank entry rows after the Word output changes', () => {
    const { props, rerender } = panel();
    fireEvent.click(screen.getByRole('button', { name: 'Add equipment' }));
    expect(screen.getAllByRole('textbox')).toHaveLength(2);
    const changedState = {
      ...state, revision: 4, outputs: [{ ...state.outputs[0], output_id: 'after', artifact: { sha256: 'after-hash' } }],
    };
    rerender(<ReportEquipmentEditor {...props} state={changedState} />);
    expect(screen.getAllByRole('textbox')).toHaveLength(1);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Discard changes' })).toBeNull();
  });

  it.each(['equipment_update', 'incremental_save', 'prepare_base'])(
    'uses the restored %s equipment output for keyboard-accessible cell warnings', operation => {
    const prepared = state.outputs[0];
    const equipment = {
      ...prepared, output_id: 'equipment', operation, parent_output_id: prepared.output_id,
      evidence: { affected_chapters: operation === 'equipment_update' ? undefined : [3, 7],
        statistics: { filled: 1, incomplete: [], unmatched: [], expired: ['DG-Q-0286'] } },
    };
    const restored = {
      ...prepared, output_id: 'restored', operation: 'live_restore', evidence: { restored_output_id: equipment.output_id },
    };
    panel({ state: { ...state, outputs: [prepared, equipment, restored] } });
    fireEvent.focus(screen.getByRole('button', { name: /Calibration expired/ }));
    expect(screen.getByRole('tooltip').textContent).toContain('25/Nov/2026');
  });
});

describe('unified equipment values',()=>{
  const digest='a'.repeat(64);
  const item=(id:string,name='Force gauge')=>({
    id,category:'Force',fields:[name,'Mark-10',id,'26/Nov/2026','26/Nov/2027'],notice:'',can_replace:true,
  });
  const reply=(...selected:EquipmentCandidate[])=>({
    ids:selected.map(row=>row.id),period:'Dec 2026',catalog_sha256:digest,selected,candidates:[],
  });
  const check=()=>fireEvent.click(screen.getByRole('button',{name:'Check equipment'}));
  const click=async(name:string)=>fireEvent.click(await screen.findByRole('button',{name}));
  const change=(name:string,value:string)=>fireEvent.change(screen.getByLabelText(name),{target:{value}});
  const id='DG-Q-0286';
  const meter='DG-Q-0639';
  const preview=()=>retainedEquipmentPreview(state)?.request;
  const current=()=>Array.from(document.querySelectorAll('tbody tr:first-child td')).map(c=>c.textContent);

  it('adopts both dates on screen and in a retained request without touching Word on check',async()=>{
    vi.mocked(getReportEquipmentSeed).mockResolvedValue(reply(item(id)));
    const view=panel({unified:true});
    check();
    await screen.findByText(/26\/Nov\/2027/);
    expect(current()[3]).toBe('25/Nov/2025');
    expect(preview()).toBeUndefined();
    await click('Use verified values · '+id);
    expect(current().slice(3,5)).toEqual(item(id).fields.slice(3));
    expect(preview()).toMatchObject({catalog_period:'Dec 2026',catalog_sha256:digest,
      equipment_rows:[{id,fields:item(id).fields,source:'catalog'}]});
    view.unmount();
    panel({unified:true});
    expect(current().slice(3,5)).toEqual(item(id).fields.slice(3));
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
  });

  it('checks the live ordered list and ignores a late reply even when the same row is reused',async()=>{
    let finish!:(val:ReturnType<typeof reply>)=>void;
    const query=vi.mocked(getReportEquipmentSeed);
    const replacement={...item(meter,'Nanovoltmeter'),status:'matched' as const};
    query.mockReturnValueOnce(new Promise(resolve=>{finish=resolve;})).mockResolvedValueOnce(reply(replacement));
    panel({unified:true});
    check();
    change('Equipment ID, row 1',meter);
    expect(current()[0]).not.toContain('Force gauge');
    check();
    await screen.findByText('Nanovoltmeter');
    expect(screen.queryByRole('button',{name:'Use verified values · '+meter})).toBeNull();
    expect(preview()?.equipment_rows).toMatchObject([{source:'catalog',fields:replacement.fields}]);
    expect(query.mock.calls[1]?.[2]).toEqual([meter]);
    await act(async()=>finish(reply(item(id))));
    expect(current()[0]).toBe('Nanovoltmeter');
    expect(preview()?.report_ids).toEqual([meter]);
  });

  it('keeps equipment in list order while removing and applying verified values',async()=>{
    const second='DG-Q-0002';
    vi.mocked(getReportEquipmentSeed).mockResolvedValue(reply(
      ...[id,second,meter].map(key=>({...item(key),status:'matched' as const}))));
    panel({unified:true});
    fireEvent.paste(screen.getByLabelText('Equipment ID, row 1'),{clipboardData:{getData:()=>second+' '+meter+' L-0001'}});
    expect(screen.queryByRole('button',{name:/Move equipment (up|down)/})).toBeNull();
    await click('Remove equipment, row 4');
    for(const row of [2,3]) {
      await click('Edit equipment, row '+row);
      change('Item, row '+row,'Handwritten');
      await click('Done editing, row '+row);
    }
    check();
    await click('Keep current · '+id);
    await click('Use all verified (2)');
    expect(vi.mocked(getReportEquipmentSeed).mock.calls[0][2]).toEqual([id,second,meter]);
    expect(preview()).toMatchObject({report_ids:[id,second,meter],equipment_rows:[
      {source:'word',fields:['Force gauge','Mark-10',id,'25/Nov/2025','25/Nov/2026']},{source:'catalog'},{source:'catalog'}]});
  });
  it('retains the previous pair only by an explicit manual choice when the catalog changes',async()=>{
    const next={...reply(item(id,'Updated gauge')),catalog_sha256:'b'.repeat(64)};
    vi.mocked(getReportEquipmentSeed).mockResolvedValueOnce(reply(item(id))).mockResolvedValueOnce(next);
    panel({unified:true});
    check();
    await click('Use verified values · '+id);
    check();
    await click('Keep current · '+id);
    expect(preview()?.catalog_sha256).toBeUndefined();
    expect(preview()?.equipment_rows).toMatchObject([{source:'manual',fields:item(id).fields}]);
    expect(screen.getByText(/manual record/)).toBeTruthy();
  });

  it('shows a test period issue even when the register and current Word fields agree',async()=>{
    const unchanged={...item(id),can_replace:false,notice:'Not valid during testing.',
      fields:['Force gauge','Mark-10',id,'25/Nov/2025','25/Nov/2026']};
    vi.mocked(getReportEquipmentSeed).mockResolvedValue(reply(unchanged));
    panel({unified:true});
    check();
    await screen.findByText(unchanged.notice);
    expect(screen.queryByText('No equipment changes')).toBeNull();
    expect(preview()).toBeUndefined();
  });

  it('keeps explicit manual details through a failed check and never inherits a previous due date',async()=>{
    vi.mocked(getReportEquipmentSeed).mockRejectedValueOnce(new Error('Register offline'));
    panel({unified:true});
    await click('Edit equipment, row 1');
    change('Last Cal., row 1','03/May/2026');
    expect(screen.getByLabelText<HTMLInputElement>('Cal. Due, row 1').value).toBe('');
    change('Cal. Due, row 1','02/May/2027');
    check();
    await screen.findByText(/Register offline/);
    change('Equipment ID, row 1','LOCAL-17');
    expect(preview()?.equipment_rows).toMatchObject([{fields:['','','LOCAL-17','','']}]);
    change('Equipment ID, row 1',id);
    expect(preview()?.equipment_rows).toMatchObject([{fields:['Force gauge','Mark-10',id,'03/May/2026','02/May/2027']}]);
  });

  it('checks a cleared list and preserves unknown and repeated pasted IDs without automatic replacement',async()=>{
    const query=vi.mocked(getReportEquipmentSeed).mockResolvedValue(reply(item(id)));
    panel({unified:true});
    await click('Remove equipment, row 1');
    check();
    await act(async()=>{});
    expect(query.mock.calls[0][2]).toEqual([]);
    await click('Add equipment');
    fireEvent.paste(screen.getByLabelText('Equipment ID, row 1'),{clipboardData:{getData:()=>id+' Q-0286 LOCAL-17'}});
    check();
    await screen.findByText(/Unknown ID/);
    expect(query.mock.calls[1][2]).toEqual([id,id,'LOCAL-17']);
    expect(screen.getAllByText(/already on the list/)).toHaveLength(2);
    expect(screen.queryByRole('button',{name:/Use verified/})).toBeNull();
    expect(retainedEquipmentPreview(state)?.state).toBe('missing');
  });
  it('protects adopted fields even for the same template IDs and keeps matching fields on equipment import',async()=>{
    const confirm=vi.spyOn(window,'confirm').mockReturnValue(false);
    expect(confirmEquipmentReplacement([id],[id],true)).toBe(false);
    expect(confirm).toHaveBeenCalledWith(expect.stringMatching(/unsaved equipment details/));
    confirm.mockReturnValue(true);
    vi.mocked(getReportEquipmentSeed).mockResolvedValue(reply(item(id)));
    vi.mocked(inspectReportEquipmentIds).mockResolvedValue({ids:[meter,id]});
    panel({unified:true});
    check();
    await click('Use verified values · '+id);
    importEquipment();
    await waitFor(()=>expect(preview()?.report_ids).toEqual([meter,id]));
    expect(preview()?.equipment_rows).toMatchObject([{source:'manual'},{source:'catalog',fields:item(id).fields}]);
  });
  it('keeps the certificate binding until an explicit switch to manual editing',async()=>{
    vi.mocked(getReportEquipmentSeed).mockResolvedValue(reply(item(id)));
    const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    panel({unified:true});
    check();
    await click('Use verified values · '+id);
    await click('Edit equipment, row 1');
    expect(confirm).toHaveBeenCalledWith(expect.stringMatching(/manual record/));
    expect(screen.queryByLabelText('Item, row 1')).toBeNull();
    expect(preview()?.catalog_sha256).toBe(digest);
    await click('Edit equipment, row 1');
    change('Item, row 1','Gauge');
    expect(preview()?.equipment_rows).toMatchObject([{source:'manual'}]);
  });
  it('fills a legacy ID-only draft on check without inheriting blanket replacement authority',async()=>{
    const legacy={edited:true,replace:true,target:JSON.stringify(['before','before-hash']),
      rows:[{key:'word-0',id},{key:'added-meter',id:meter}],catalog:digest};
    runtimeLocalStorage.setItem('report-equipment:'+state.project_id,JSON.stringify(legacy));
    vi.mocked(getReportEquipmentSeed).mockResolvedValue(reply(item(id),{...item(meter),status:'matched'}));
    expect(retainedEquipmentPreview(state)?.state).toBe('missing');
    panel({unified:true});
    check();
    await click('Keep current · '+id);
    expect(preview()?.replace_reviewed).toBeUndefined();
    expect(preview()?.equipment_rows).toMatchObject([
      {source:'word',fields:['Force gauge','Mark-10',id,'25/Nov/2025','25/Nov/2026']},
      {source:'catalog',fields:item(meter).fields},
    ]);
  });

  it('ignores an earlier period arriving after an identical ID list was checked again',async()=>{
    const initial='01/Oct/2026',next='01/Dec/2026';
    const query=vi.mocked(getReportEquipmentSeed);
    let finish!:(val:ReturnType<typeof reply>)=>void;
    query.mockReturnValueOnce(new Promise(resolve=>{finish=resolve;}))
      .mockResolvedValueOnce({...reply(item(id,'Current certificate')),period:next});
    const view=panel({unified:true,datesTested:initial});
    check();
    view.rerender(<ReportEquipmentEditor {...view.props} datesTested={next}/>);
    check();
    await screen.findByText(/Current certificate/);
    await act(async()=>finish({...reply(item(id,'Earlier certificate')),period:initial}));
    expect(screen.queryByText(/Earlier certificate/)).toBeNull();
    await click('Use verified values · '+id);
    expect(preview()).toMatchObject({catalog_period:next,equipment_rows:[{fields:item(id,'Current certificate').fields}]});
  });

  it('sends an explicit empty period for seed lookup and never offers an earlier certificate',async()=>{
    const query=vi.mocked(getReportEquipmentSeed);
    const block=chapter.blocks[0];
    if(block.kind!=='table') throw new Error('Expected the equipment table');
    const empty={...chapter,blocks:[{...block,rows:block.rows.slice(0,1)}]};
    const issue='Check Dates Tested in Header.';
    query.mockResolvedValueOnce({...reply({...item(id),can_replace:false}),period:'',period_issue:issue})
      .mockResolvedValueOnce({...reply(item(id)),period:'01/Dec/2026'});
    panel({unified:true,datesTested:'',chapter:empty});
    await screen.findByText(issue);
    expect(query).toHaveBeenCalledWith(state.project_id,state.revision,undefined,expect.any(AbortSignal),'');
    expect(screen.queryByText('Use verified values')).toBeNull();
    check();
    await screen.findByText(/Dates tested changed/);
    expect(screen.queryByText('Use verified values')).toBeNull();
    expect(preview()).toBeUndefined();
  });

  it('fills new typed and pasted IDs on explicit check without adopting existing differences',async()=>{
    const psu='DG-Q-0010';
    const matched=(key:string)=>({...item(key),status:'matched' as const});
    const query=vi.mocked(getReportEquipmentSeed).mockResolvedValue({
      ...reply(matched(id),matched(psu),matched(meter)),ids:[id,psu,meter,'DG-Q-0999',''],period:'01/Dec/2026',
    });
    panel({unified:true,datesTested:'01/Dec/2026'});
    await click('Add equipment');
    change('Equipment ID, row 2',psu);
    fireEvent.paste(screen.getByLabelText('Equipment ID, row 2'),{clipboardData:{getData:()=>meter+' Q-0999'}});
    await click('Add equipment');
    expect(query).not.toHaveBeenCalled();
    expect(preview()?.catalog_sha256).toBeUndefined();
    check();
    await screen.findByRole('button',{name:'Use verified values · '+id});
    expect(preview()?.equipment_rows).toMatchObject([{source:'word'},
      {source:'catalog',fields:item(psu).fields},{source:'catalog',fields:item(meter).fields},
      {source:'manual',fields:['','','DG-Q-0999','','']}]);
    expect(screen.queryByRole('button',{name:'Use verified values · '+psu})).toBeNull();
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
  });

  it('fills ID-only Word and recovered rows, leaving existing differences for review',async()=>{
    const psu='DG-Q-0010';
    const block=chapter.blocks[0];
    if(block.kind!=='table') throw new Error('Expected the equipment table');
    const savedChapter={...chapter,blocks:[{...block,rows:[...block.rows,[' ','',psu,'','']]}]};
    const draft={version:2,edited:true,target:JSON.stringify(['before','before-hash']),
      rows:[{key:'word-0',id},{key:'word-1',id:psu},{key:'restored-meter',id:meter}]};
    runtimeLocalStorage.setItem('report-equipment:'+state.project_id,JSON.stringify(draft));
    const query=vi.mocked(getReportEquipmentSeed).mockResolvedValue(reply(
      item(id), {...item(psu),status:'matched'}, {...item(meter),status:'matched'},
    ));
    panel({unified:true,chapter:savedChapter});
    expect(query).not.toHaveBeenCalled();
    check();
    await screen.findByRole('button',{name:'Use verified values · '+id});
    expect(preview()?.equipment_rows).toMatchObject([
      {source:'word'},
      {source:'catalog',fields:item(psu).fields},
      {source:'catalog',fields:item(meter).fields},
    ]);
    expect(screen.queryByRole('button',{name:'Use verified values · '+psu})).toBeNull();
    expect(screen.queryByRole('button',{name:'Use verified values · '+meter})).toBeNull();
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
  });

  it('fills a project seed only on explicit check and leaves duplicate, incomplete and manual rows',async()=>{
    const query=vi.mocked(getReportEquipmentSeed);
    const seed={...item(id),status:'matched' as const};
    const manual={...item(meter),status:'matched' as const};
    const denied={...item('DG-Q-0010'),status:'matched' as const,can_replace:false,notice:'Earlier certificate needed.'};
    const copy={...item('DG-Q-0002'),status:'matched' as const};
    query.mockResolvedValueOnce(reply(seed)).mockResolvedValueOnce({...reply(seed,manual,denied,copy),ids:[id,meter,denied.id,copy.id,copy.id]});
    const block=chapter.blocks[0];
    if(block.kind!=='table') throw new Error('Expected equipment table');
    panel({unified:true,chapter:{...chapter,blocks:[{...block,rows:block.rows.slice(0,1)}]}});
    await screen.findByRole('button',{name:'Use verified values · '+id});
    expect(preview()).toBeUndefined();
    fireEvent.paste(screen.getByLabelText('Equipment ID, row 1'),{clipboardData:{getData:()=>meter+' Q-0010 Q-0002 Q-0002'}});
    await click('Edit equipment, row 2');
    change('Item, row 2','Keep me');
    check();
    await screen.findByText(denied.notice);
    expect(preview()?.catalog_sha256).toBe(digest);
    expect(preview()?.equipment_rows).toMatchObject([{source:'catalog',fields:seed.fields},
      {source:'manual',fields:['Keep me','',meter,'','']},{source:'manual'},{source:'manual'},{source:'manual'}]);
    expect(screen.getByRole('button',{name:'Use verified values · '+meter})).toBeTruthy();
  });

  it.each([true,false])('closes blank manual inputs on completion (editing before check: %s)',async before=>{
    let finish!:(val:ReturnType<typeof reply>)=>void;
    vi.mocked(getReportEquipmentSeed).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;}));
    panel({unified:true});
    await click('Add equipment');
    change('Equipment ID, row 2',meter);
    if(before) await click('Edit equipment, row 2');
    check();
    if(!before) await click('Edit equipment, row 2');
    const matched={...item(meter),status:'matched' as const};
    matched.fields[2]=before?'Q-0639':'dg-q-0639';
    await act(async()=>finish(reply(item(id),matched)));
    expect(preview()?.equipment_rows).toMatchObject([{source:'word'},{source:'catalog'}]);
    expect(preview()?.equipment_rows?.[1].fields[2]).toBe(matched.fields[2]);
    expect(screen.queryByLabelText('Item, row 2')).toBeNull();
    expect(screen.getByRole('button',{name:'Use verified values · '+id})).toBeTruthy();
    const confirm=vi.spyOn(window,'confirm').mockReturnValue(false);
    await click('Edit equipment, row 2');
    expect(confirm).toHaveBeenCalledWith(expect.stringMatching(/manual record/));
    expect(preview()?.catalog_sha256).toBe(digest);
  });
});

import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../../api/runtime.testHelpers';
import { getReportEquipmentSeed, inspectReportEquipmentIds, updateWorkingCopyEquipment, type ReportAuthoringState } from '../../api/reportAuthoring';
import type { ReportChapter } from '../../api/reportChapters';
import { finishEquipmentDraftImport, readEquipmentDraftForTemplate, ReportEquipmentEditor } from './ReportEquipmentEditor';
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

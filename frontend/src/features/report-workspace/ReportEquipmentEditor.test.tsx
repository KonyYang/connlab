import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../../api/runtime.testHelpers';
import { getReportEquipmentSeed, inspectReportEquipmentIds, updateWorkingCopyEquipment, type ReportAuthoringState } from '../../api/reportAuthoring';
import type { ReportChapter } from '../../api/reportChapters';
import { ReportEquipmentEditor } from './ReportEquipmentEditor';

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
afterEach(cleanup);

describe('Chapter 7 equipment editor', () => {
  it('fills a new ID-only row and uses the entire chosen list for an explicit update', async () => {
    const { props } = panel();
    expect(screen.queryByRole('columnheader', { name: 'Status' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Add equipment' }));
    const next = screen.getByRole('textbox', { name: 'Equipment ID, row 2' });
    expect(document.activeElement).toBe(next);
    fireEvent.change(next, { target: { value: 'q-0148' } });
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
    expect(props.onDirtyChange).toHaveBeenLastCalledWith(true, true);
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

  it('imports ordered unique IDs without writing the report and restores the draft after reopening', async () => {
    vi.mocked(inspectReportEquipmentIds).mockResolvedValue({ ids: ['Q-0286', 'L-0123', 'DG-L-0123', 'DG-Q-0148'] });
    const first = panel();
    const file = new File(['document'], 'EquipmentID.docx');
    fireEvent.change(screen.getByLabelText('EquipmentID document'), { target: { files: [file] } });
    await screen.findByDisplayValue('DG-L-0123');
    expect(inspectReportEquipmentIds).toHaveBeenCalledWith('test-project', file);
    expect(updateWorkingCopyEquipment).not.toHaveBeenCalled();
    first.unmount();

    panel();
    expect(screen.getAllByRole('textbox').map(input => (input as HTMLInputElement).value))
      .toEqual(['DG-Q-0286', 'DG-L-0123', 'DG-Q-0148']);
    fireEvent.click(screen.getByRole('button', { name: 'Add equipment' }));
    const added = screen.getByRole('textbox', { name: 'Equipment ID, row 4' });
    expect(document.activeElement).toBe(added);
    fireEvent.change(added, { target: { value: 'Q-9999' } });
    expect(screen.getByRole('textbox', { name: 'Equipment ID, row 2' })).toHaveProperty('value', 'DG-L-0123');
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

  it('uses the restored equipment output for keyboard-accessible cell warnings', () => {
    const prepared = state.outputs[0];
    const equipment = {
      ...prepared, output_id: 'equipment', operation: 'equipment_update', parent_output_id: prepared.output_id,
      evidence: { statistics: { filled: 1, incomplete: [], unmatched: [], expired: ['DG-Q-0286'] } },
    };
    const restored = {
      ...prepared, output_id: 'restored', operation: 'live_restore', evidence: { restored_output_id: equipment.output_id },
    };
    panel({ state: { ...state, outputs: [prepared, equipment, restored] } });
    fireEvent.focus(screen.getByRole('button', { name: /Calibration expired/ }));
    expect(screen.getByRole('tooltip').textContent).toContain('25/Nov/2026');
  });
});

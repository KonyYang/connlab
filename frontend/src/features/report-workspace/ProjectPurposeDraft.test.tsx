import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiRequestError } from '../../api/client';
import * as api from '../../api/reportPurpose';
import { ProjectPurposeDraft } from './ProjectPurposeDraft';

vi.mock('../../api/reportPurpose', () => ({
  getPurposeDraft: vi.fn(), savePurposeDraft: vi.fn(), getPurposeTemplates: vi.fn(),
  inspectPurposeTemplate: vi.fn(), createPurposeTemplate: vi.fn(),
}));

const empty = { revision: 0, text: '', template_id: null };
const historical = { id: 'prior', name: 'Qualification', source_name: 'Previous Rev_B.docx',
  source_sha256: 'a'.repeat(64), text: 'Verify {{product}} to {{specification}}.' };

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.getPurposeDraft).mockResolvedValue(empty);
  vi.mocked(api.getPurposeTemplates).mockResolvedValue({ templates: [historical] });
});
afterEach(cleanup);

it('chooses and edits historical Purpose before a Matrix or Word exists, saves and reopens', async () => {
  const changed = vi.fn();
  const first = render(<ProjectPurposeDraft projectId="new-project" onDirtyChange={changed} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Choose historical wording' }));
  fireEvent.change(await screen.findByLabelText('Saved Purpose wording'), { target: { value: historical.id } });
  expect(screen.getByText(/Previous Rev_B.docx/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Use this wording' }));
  expect(screen.getByLabelText('Project Purpose')).toHaveProperty('value', historical.text);
  const text = 'Verify the new connector to {{specification}}.\nInspect the two modified pairs.';
  fireEvent.change(screen.getByLabelText('Project Purpose'), { target: { value: text } });
  expect(screen.getByText('Fields to complete · {{specification}}')).toBeTruthy();
  expect(changed).toHaveBeenLastCalledWith(true);

  const saved = { revision: 1, text, template_id: historical.id };
  vi.mocked(api.savePurposeDraft).mockResolvedValue(saved);
  fireEvent.click(screen.getByRole('button', { name: 'Save project Purpose' }));
  await screen.findByText('Saved to project');
  expect(api.savePurposeDraft).toHaveBeenCalledWith('new-project', { expected_revision: 0, text, template_id: historical.id });
  await waitFor(() => expect(changed).toHaveBeenLastCalledWith(false));
  expect(api.createPurposeTemplate).not.toHaveBeenCalled();

  first.unmount();
  vi.mocked(api.getPurposeDraft).mockResolvedValue(saved);
  render(<ProjectPurposeDraft projectId="new-project" />);
  expect(await screen.findByLabelText('Project Purpose')).toHaveProperty('value', text);
  expect(screen.getByRole('button', { name: 'Save project Purpose' })).toHaveProperty('disabled', true);
});

it('keeps the local edit and can explicitly reconcile it against the latest revision', async () => {
  vi.mocked(api.getPurposeDraft).mockResolvedValueOnce({ revision: 1, text: 'Original text', template_id: null })
    .mockResolvedValueOnce({ revision: 2, text: 'Another engineer’s text', template_id: null });
  vi.mocked(api.savePurposeDraft).mockRejectedValueOnce(new ApiRequestError('Revision conflict', 409, {}))
    .mockResolvedValueOnce({ revision: 3, text: 'Merged text', template_id: null });
  render(<ProjectPurposeDraft projectId="project" />);
  const field = await screen.findByLabelText('Project Purpose');
  fireEvent.change(field, { target: { value: 'My edit' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save project Purpose' }));
  await screen.findByText('Another engineer’s text');
  expect(field).toHaveProperty('value', 'My edit');
  expect(screen.getByRole('button', { name: 'Save project Purpose' })).toHaveProperty('disabled', true);
  fireEvent.change(field, { target: { value: 'Merged text' } });
  fireEvent.click(screen.getByRole('button', { name: 'Keep my edited text' }));
  expect(api.savePurposeDraft).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: 'Save project Purpose' }));
  await screen.findByText('Saved to project');
  expect(api.savePurposeDraft).toHaveBeenLastCalledWith('project', { expected_revision: 2, text: 'Merged text', template_id: null });
});

it('extracts and reviews historical wording before explicitly publishing a shared template', async () => {
  vi.mocked(api.getPurposeTemplates).mockResolvedValue({ templates: [] });
  vi.mocked(api.inspectPurposeTemplate).mockResolvedValue({ source_name: historical.source_name,
    source_sha256: historical.source_sha256, text: 'Test old sample A.' });
  vi.mocked(api.createPurposeTemplate).mockResolvedValue(historical);
  render(<ProjectPurposeDraft projectId="project" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Choose historical wording' }));
  await screen.findByText('No saved Purpose wording yet.');
  fireEvent.click(screen.getByText('Add reusable wording'));
  const file = new File(['fixture'], 'Previous Rev_B.docx');
  fireEvent.change(screen.getByLabelText('Extract Purpose from a Word report'), { target: { files: [file] } });
  const reusable = await screen.findByLabelText('Reusable text');
  expect(api.inspectPurposeTemplate).toHaveBeenCalledWith(file);
  expect(api.createPurposeTemplate).not.toHaveBeenCalled();
  fireEvent.change(reusable, { target: { value: historical.text } });
  fireEvent.change(screen.getByLabelText('Wording name'), { target: { value: 'Qualification' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save reusable wording' }));
  expect(await screen.findByText('Wording saved for use across projects.')).toBeTruthy();
  expect(api.createPurposeTemplate).toHaveBeenCalledWith({ name: 'Qualification', source_name: historical.source_name,
    source_sha256: historical.source_sha256, text: historical.text });
  expect(screen.getByLabelText('Project Purpose')).toHaveProperty('value', '');
  expect(api.savePurposeDraft).not.toHaveBeenCalled();
});

it('keeps editing available if shared templates cannot load and retries only the failed read', async () => {
  vi.mocked(api.getPurposeTemplates).mockRejectedValueOnce(new Error('Cannot load the library'));
  render(<ProjectPurposeDraft projectId="project" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Choose historical wording' }));
  await screen.findByRole('alert');
  fireEvent.change(screen.getByLabelText('Project Purpose'), { target: { value: 'Manual purpose' } });
  fireEvent.click(screen.getByRole('button', { name: 'Retry loading wording' }));
  await waitFor(() => expect(screen.getByLabelText('Saved Purpose wording')).toBeTruthy());
  expect(screen.getByLabelText('Project Purpose')).toHaveProperty('value', 'Manual purpose');
  expect(api.getPurposeDraft).toHaveBeenCalledTimes(1);
});

it('reviews distinct candidates from a batch and reports a failed file without losing usable extracts', async () => {
  vi.mocked(api.getPurposeTemplates).mockResolvedValue({ templates: [] });
  const first = { text: 'Verify pins.', source_sha256: '1'.repeat(64), source_name: 'Pins.docx' };
  const second = { text: 'Inspect seals.', source_sha256: '2'.repeat(64), source_name: 'Seals.docx' };
  vi.mocked(api.inspectPurposeTemplate).mockResolvedValueOnce(first)
    .mockRejectedValueOnce(new Error('Missing Purpose heading'))
    .mockResolvedValueOnce({ ...first, source_name: 'Duplicate.docx' }).mockResolvedValueOnce(second);
  render(<ProjectPurposeDraft projectId="project" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Choose historical wording' }));
  await screen.findByText('No saved Purpose wording yet.');
  fireEvent.click(screen.getByText('Add reusable wording'));
  const files = ['Pins', 'Unreadable', 'Duplicate', 'Seals'].map(name => new File([], name + '.docx'));
  fireEvent.change(screen.getByLabelText('Extract Purpose from a Word report'), { target: { files } });
  const picker = await screen.findByLabelText('Candidate source');
  expect((picker as HTMLSelectElement).options).toHaveLength(2);
  expect(screen.getByText('1 duplicate wording entry skipped.')).toBeTruthy();
  expect(screen.getByText('Unreadable.docx · Missing Purpose heading')).toBeTruthy();
  fireEvent.change(picker, { target: { value: second.source_sha256 } });
  expect(screen.getByLabelText('Reusable text')).toHaveProperty('value', second.text);
  expect(api.createPurposeTemplate).not.toHaveBeenCalled();
});

it('shows confirmed project values beside pending placeholders without changing the saved wording', async () => {
  vi.mocked(api.getPurposeDraft).mockResolvedValue({
    revision: 3, template_id: null, text: 'Test {{product}} per {{specification}}.',
    confirmed_fields: { product: 'Connector A' },
  });
  render(<ProjectPurposeDraft projectId="project" />);
  expect(await screen.findByText('Fields to complete · {{specification}}')).toBeTruthy();
  expect(screen.getByText('Confirmed project fields · {{product}} → Connector A')).toBeTruthy();
  expect(screen.getByLabelText('Project Purpose')).toHaveProperty('value', 'Test {{product}} per {{specification}}.');
  expect(api.savePurposeDraft).not.toHaveBeenCalled();
});

it('persists clearing a suggested project draft and does not restore it when reopened',async()=>{
  const startup = {info:{purpose_revision:0,suggested_purpose:'Suggested wording.',resolved_purpose:'Suggested wording.',fields:[]},
    onSaved:vi.fn(),actions:()=>null};
  const cleared = {...empty,revision:1};
  vi.mocked(api.savePurposeDraft).mockResolvedValue(cleared);
  const view = render(<ProjectPurposeDraft projectId="project" startup={startup}/>);
  await screen.findByText('Suggested wording.');
  fireEvent.click(screen.getByRole('button',{name:'Edit Purpose'}));
  fireEvent.change(screen.getByLabelText('Project Purpose'),{target:{value:''}});
  fireEvent.click(screen.getByRole('button',{name:'Save project Purpose'}));
  await screen.findByText('Saved to project');
  expect(api.savePurposeDraft).toHaveBeenCalledWith('project',{text:'',template_id:null,expected_revision:0});
  view.unmount();
  vi.mocked(api.getPurposeDraft).mockResolvedValue(cleared);
  render(<ProjectPurposeDraft projectId="project" startup={startup}/>);
  await screen.findByText('Saved to project');
  fireEvent.click(screen.getByRole('button',{name:'Edit Purpose'}));
  expect(screen.getByLabelText('Project Purpose')).toHaveProperty('value','');
});

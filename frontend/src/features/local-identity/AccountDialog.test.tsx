import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AccountDialog } from './AccountDialog';
let profile = { profile: null as { display_name: string; prepared_title?: string } | null, busy: false, error: null as string | null };
vi.mock('../../currentUser', () => ({ useCurrentProfile: () => profile, saveCurrentProfile: vi.fn() }));
import { saveCurrentProfile } from '../../currentUser';
beforeEach(() => { profile = { profile: null, busy: false, error: null }; vi.resetAllMocks(); });
it('has one concise heading and shows only the field error when the profile could not load', async () => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
  profile.error = 'Could not load the project leader name. Please retry.';
  render(<AccountDialog onClose={vi.fn()} />);
  expect(screen.getByRole('dialog', { name: 'Project Leader' })).toBeTruthy();
  expect(screen.getAllByText('Project Leader')).toHaveLength(1);
  expect(screen.getByRole('textbox', { name: 'Project Leader' })).toBeTruthy();
  expect(screen.getByText('Default name for new projects and reports.')).toBeTruthy();
  fireEvent.submit(screen.getByRole('button', { name: 'Save' }).closest('form')!);
  expect(screen.getAllByRole('alert')).toHaveLength(1);
  expect(screen.getByRole('alert').textContent).toBe('Enter the project leader name.');
});
it('validates the name and saves it with the selected report title', async () => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
  const onClose = vi.fn();
  render(<AccountDialog onClose={onClose} />);
  expect(screen.getAllByRole('textbox')).toHaveLength(1);
  expect(screen.queryByText(/Register|Password|Remember login|Username/i)).toBeNull();
  const input = screen.getByRole('textbox', { name: 'Project Leader' });
  const title = screen.getByRole('combobox', { name: 'Default job title' });
  expect(title).toHaveProperty('value', 'Lab Test Engineer');
  expect(screen.getAllByRole('option').map(option => option.textContent))
    .toEqual(['Lab Test Engineer', 'Lab Test Technician']);
  fireEvent.submit(screen.getByRole('button', { name: 'Save' }).closest('form')!);
  expect(screen.getByRole('alert').textContent).toBe('Enter the project leader name.');
  expect(input.getAttribute('aria-invalid')).toBe('true');
  expect(document.activeElement).toBe(input);
  expect(saveCurrentProfile).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { value: 'x'.repeat(81) } });
  expect(screen.getByRole('alert').textContent).toBe('Use 80 characters or fewer.');
  fireEvent.change(input, { target: { value: ' 张 三 ' } });
  fireEvent.change(title, { target: { value: 'Lab Test Technician' } });
  fireEvent.submit(screen.getByRole('button', { name: 'Save' }).closest('form')!);
  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect(saveCurrentProfile).toHaveBeenCalledWith('张 三', 'Lab Test Technician');
});

it('shows the saved report title, and cancelling leaves the profile unchanged', () => {
  profile.profile = { display_name: 'Even Yang', prepared_title: 'Lab Test Technician' };
  const onClose = vi.fn();
  render(<AccountDialog onClose={onClose} />);
  const title = screen.getByRole('combobox', { name: 'Default job title' });
  expect(title).toHaveProperty('value', 'Lab Test Technician');
  fireEvent.change(title, { target: { value: 'Lab Test Engineer' } });
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(onClose).toHaveBeenCalledOnce();
  expect(saveCurrentProfile).not.toHaveBeenCalled();
});

it('loads the saved name without replacing a job title already selected in the dialog', () => {
  const onClose = vi.fn();
  const view = render(<AccountDialog onClose={onClose} />);
  const title = screen.getByRole('combobox', { name: 'Default job title' });
  fireEvent.change(title, { target: { value: 'Lab Test Technician' } });
  profile.profile = { display_name: 'Even Yang', prepared_title: 'Lab Test Engineer' };
  view.rerender(<AccountDialog onClose={onClose} />);
  expect(screen.getByRole('textbox', { name: 'Project Leader' })).toHaveProperty('value', 'Even Yang');
  expect(title).toHaveProperty('value', 'Lab Test Technician');
});

it('saves a name change without writing the unreviewed title when the profile could not load', async () => {
  profile.error = 'Could not load the project leader name. Please retry.';
  const onClose = vi.fn();
  render(<AccountDialog onClose={onClose} />);
  expect(screen.getByRole('combobox', { name: 'Default job title' })).toHaveProperty('value', 'Lab Test Engineer');
  fireEvent.change(screen.getByRole('textbox', { name: 'Project Leader' }), { target: { value: 'Even Yang' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await waitFor(() => expect(onClose).toHaveBeenCalled());
  expect(saveCurrentProfile).toHaveBeenCalledWith('Even Yang', undefined);
});

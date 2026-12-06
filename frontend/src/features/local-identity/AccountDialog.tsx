import { useEffect, useRef, useState, type FormEvent } from 'react';
import { saveCurrentProfile, useCurrentProfile } from '../../currentUser';
import { DEFAULT_LAB_TEST_TITLE, LAB_TEST_TITLES, profileSaveError, type LabTestTitle } from '../../api/localIdentity';
import './localIdentity.css';

function nameIssue(value: string): string | null {
  if (!value.trim()) return 'Enter the project leader name.';
  if (/[\u0000-\u001f\u007f\ud800-\udfff]/u.test(value)) return 'Remove invalid or control characters from the name.';
  if (Array.from(value.trim()).length > 80) return 'Use 80 characters or fewer.';
  return null;
}

export function AccountDialog({ onClose, locked = false, returnFocus }: {
  onClose: () => void; locked?: boolean; returnFocus?: HTMLElement | null;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const profile = useCurrentProfile();
  const touched = useRef({ name: false, title: false });
  const [name, setName] = useState(profile.profile?.display_name ?? '');
  const [title, setTitle] = useState<LabTestTitle>(profile.profile?.prepared_title ?? DEFAULT_LAB_TEST_TITLE);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [dismissedProfileError, setDismissedProfileError] = useState<string | null>(null);
  const busy = profile.busy || locked;
  const errorMessage = fieldError || saveError || (profile.error !== dismissedProfileError ? profile.error : null);
  useEffect(() => {
    if (!touched.current.name) setName(profile.profile?.display_name ?? '');
    if (!touched.current.title) setTitle(profile.profile?.prepared_title ?? DEFAULT_LAB_TEST_TITLE);
  }, [profile.profile]);
  useEffect(() => {
    const node = dialog.current;
    const previous = document.activeElement as HTMLElement | null;
    node?.showModal();
    return () => { node?.close(); (returnFocus?.isConnected ? returnFocus : previous)?.focus(); };
  }, [returnFocus]);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const issue = nameIssue(name);
    setFieldError(issue); setSaveError(null);
    if (issue) { input.current?.focus(); return; }
    try { await saveCurrentProfile(name.trim(), touched.current.title ? title : undefined); onClose(); }
    catch (error) {
      const failure = profileSaveError(error);
      if (failure.nameField) { setFieldError(failure.message); input.current?.focus(); }
      else setSaveError(failure.message);
    }
  }
  return <dialog ref={dialog} className="local-identity-dialog" aria-labelledby="local-profile-title"
    onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
    <form noValidate onSubmit={event => void submit(event)}>
      <header><h2 id="local-profile-title">Project Leader</h2>
        <button type="button" className="local-identity-close" aria-label="Close Project Leader settings" disabled={busy} onClick={onClose}>×</button></header>
      <input ref={input} autoFocus autoComplete="name" value={name} disabled={busy} aria-labelledby="local-profile-title"
        aria-invalid={Boolean(fieldError)} aria-describedby={fieldError ? 'local-profile-name-error local-profile-help' : 'local-profile-help'}
        onChange={event => {
          touched.current.name = true; setName(event.target.value); setSaveError(null); setDismissedProfileError(profile.error);
          if (fieldError) setFieldError(nameIssue(event.target.value));
        }} />
      {errorMessage && <p id="local-profile-name-error" role="alert">{errorMessage}</p>}
      <p id="local-profile-help">Default name for new projects and reports.</p>
      <label>Default job title
        <select value={title} disabled={busy} onChange={event => {
          const selected = LAB_TEST_TITLES.find(option => option === event.target.value);
          if (selected) {
            touched.current.title = true; setTitle(selected); setSaveError(null); setDismissedProfileError(profile.error);
          }
        }}>
          {LAB_TEST_TITLES.map(option => <option key={option}>{option}</option>)}
        </select>
      </label>
      <footer><button type="button" disabled={busy} onClick={onClose}>Cancel</button>
        <button type="submit" className="primary-action" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button></footer>
    </form>
  </dialog>;
}

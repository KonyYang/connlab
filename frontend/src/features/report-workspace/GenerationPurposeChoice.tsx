type Props = {
  comparison: { current_word: string; project_draft: string };
  value: string | undefined;
  onChange: (value: string) => void;
  disabled?: boolean;
};

export function GenerationPurposeChoice({ comparison, value, onChange, disabled }: Props) {
  return <fieldset className="project-purpose" disabled={disabled}>
    <legend>Chapter 1 · Choose Purpose for this Word report</legend>
    <strong>Current Word</strong><blockquote>{comparison.current_word || '(Empty chapter)'}</blockquote>
    <button type="button" onClick={() => onChange(comparison.current_word)}>Keep current Word wording</button>
    <strong>Project draft</strong><blockquote>{comparison.project_draft || '(Empty draft)'}</blockquote>
    <button type="button" onClick={() => onChange(comparison.project_draft)}>Use project draft wording</button>
    <label>Purpose to generate<textarea rows={5} maxLength={40000} value={value ?? ''}
      placeholder="Choose either wording or enter a merged version." onChange={event => onChange(event.target.value)} /></label>
  </fieldset>;
}

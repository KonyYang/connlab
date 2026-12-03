import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { GenerationPurposeChoice } from './GenerationPurposeChoice';

it('keeps both original wordings visible and lets the engineer choose or merge for this generation', () => {
  function Comparison() {
    const [value, setValue] = useState<string>();
    return <GenerationPurposeChoice comparison={{ current_word: 'Engineer’s Word text', project_draft: 'Saved draft' }}
      value={value} onChange={setValue} />;
  }
  render(<Comparison />);
  const target = screen.getByRole('textbox', { name: 'Purpose to generate' });
  expect(target).toHaveProperty('value', '');
  fireEvent.click(screen.getByRole('button', { name: 'Keep current Word wording' }));
  expect(target).toHaveProperty('value', 'Engineer’s Word text');
  fireEvent.click(screen.getByRole('button', { name: 'Use project draft wording' }));
  expect(target).toHaveProperty('value', 'Saved draft');
  fireEvent.change(target, { target: { value: 'Merged draft and Word' } });
  expect(target).toHaveProperty('value', 'Merged draft and Word');
  expect(screen.getByText('Engineer’s Word text')).toBeTruthy();
});

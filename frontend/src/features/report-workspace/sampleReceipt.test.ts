import { expect, it } from 'vitest';
import { parseReceipt, setDates, previewLead, receiptProblem } from './sampleReceipt';

it('keeps an undated draft but avoids saving a dangling second date', () => {
  const parts = parseReceipt('Samples were received on Sep 21, 2026.')!;
  expect(receiptProblem([{text:setDates(parts,[])}])).toBe('');
  expect(receiptProblem([{text:setDates(parts,['2026-09-21',''])}])).toContain('empty receipt date');
});

it('changes three deliveries without editing dates in the inspection or client note', () => {
  const text = 'Samples were received on Sep.21, 2026 and Sep. 25, 2026. Check again on Oct 01, 2026.';
  const parsed = parseReceipt(text)!;
  expect(parsed.dates.map(d => d.iso)).toEqual(['2026-09-21','2026-09-25']);
  const next = setDates(parsed, ['2026-09-21','2026-09-24','2026-09-25']);
  expect(next).toBe('Samples were received on Sep.21, 2026, Sep 24, 2026 and Sep. 25, 2026. Check again on Oct 01, 2026.');
  expect(setDates(parseReceipt(next)!, ['2026-09-25'])).toBe('Samples were received on Sep. 25, 2026. Check again on Oct 01, 2026.');
});

it('expands a shared year only on explicit change and keeps uncertain dates manual', () => {
  const parsed = parseReceipt('Samples were received on Jan. 21, Jan. 22 and May 07, 2026.')!;
  expect(parsed.dates.map(d => d.iso)).toEqual(['2026-01-21','2026-01-22','2026-05-07']);
  expect(setDates(parsed,['2026-01-22'])).toBe('Samples were received on Jan 22, 2026.');
  for (const token of ['03/04/2026','Feb. 30, 2026','Nov 1, 2025 and Jan 1','Jul 1, 2026 for customer A']) {
    expect(parseReceipt('Samples were received on '+token+'.')).toBeUndefined();
  }
});

it('only previews automatic figure references for known leads', () => {
  const standard = 'Details of the submitted samples are given in the table below';
  expect(previewLead(standard+'.',1,3)).toBe(standard+' and illustrated in Figures 1~3.');
  expect(previewLead(standard+'. Keep this.',1,2)).toBe(standard+' and illustrated in Figures 1&2. Keep this.');
  expect(previewLead(standard+' and illustrated in Figures 1~3.',1,0)).toBe(standard+'.');
  expect(previewLead('Keep Figure 2 for the client.',1,4)).toBe('Keep Figure 2 for the client.');
});

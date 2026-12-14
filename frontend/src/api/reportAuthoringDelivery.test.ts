import { afterEach, expect, it, vi } from 'vitest';
import { previewReportConsistency, reviewReportConsistency } from './reportAuthoringDelivery';

const identity = { expected_revision: 8, output_id: 'word', output_sha256: 'a'.repeat(64) };
const busy = () => Response.json({detail: {
  code:'project_registry_busy', message:'Project folder generation is already running.',
}}, {status:409});

vi.mock('./runtime', () => ({ boundFetch: (...args:Parameters<typeof fetch>) => fetch(...args) }));
afterEach(() => { vi.unstubAllGlobals(); });

it('rechecks the same Word snapshot after the review lock is released', async () => {
  const call = vi.fn().mockResolvedValueOnce(busy()).mockResolvedValueOnce(Response.json({can_save:false}));
  vi.stubGlobal('fetch', call);
  await expect(previewReportConsistency('P', identity)).resolves.toEqual({can_save:false});
  expect(call).toHaveBeenCalledTimes(2);
  expect(call.mock.calls[0][1].body).toBe(call.mock.calls[1][1].body);
});

it('does not retry stale comparisons or a review submission', async () => {
  const call = vi.fn().mockResolvedValueOnce(Response.json({detail:'Word changed'}, {status:409}))
    .mockResolvedValueOnce(busy());
  vi.stubGlobal('fetch', call);
  await expect(previewReportConsistency('P', identity)).rejects.toThrow('Word changed');
  await expect(reviewReportConsistency('P', {...identity, consistency_sha256:'b'.repeat(64),
    decisions:[{id:'specification-basis',reason:'Checked application'}]})).rejects.toMatchObject({status:409});
  expect(call).toHaveBeenCalledTimes(2);
});

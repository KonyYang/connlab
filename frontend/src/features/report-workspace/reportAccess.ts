import type { LiveReport } from '../../api/reportAuthoring';

// Delivery history and Chapter 8 wording are not proof of release of this output.
export function reportAccess(live?:LiveReport) {
  const issued = !!live?.issued;
  const locked = issued || !!live?.protected;
  return {
    locked,
    label: issued ? 'Issued · Protected' : locked ? 'Protected' : '',
    reason: live?.protection_reason || (issued ? 'Start a new revision before editing this report.' : ''),
    successorOnly: issued && !!live?.can_revise && live.status === 'current' && !live.busy,
  };
}

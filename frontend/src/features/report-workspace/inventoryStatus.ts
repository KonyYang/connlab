import type {ReportInventory} from '../../api/reportAuthoringBatch';

// A partial scan can still supply individually verified candidates.
export function inventoryStatus(inventory:ReportInventory) {
  if (inventory.available===false || !inventory.root_token) return 'failed';
  if (inventory.reason || inventory.warnings.length ||
    inventory.items.some(item=>item.status==='blocked' || item.status==='candidate' && !item.file_token))
    return 'partial';
  return 'complete';
}

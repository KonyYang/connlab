import { cloneElement, isValidElement, type ReactNode } from 'react';
import { UiIcon, type UiIconName } from '../../components/common/UiIcon';

type Entry = { title: string; description: string; icon: UiIconName | 'force' | 'curve'; action: 'open' | 'folder' | 'report' | 'encrypt'; keywords?: string[] };

export const catalog = {
  plan: { title: 'Matrix & fee planning', description: 'Plan tests and estimate fees without creating a project.', icon: 'project-overview', action: 'open' },
  force: { title: 'Mechanical force summary', description: 'Create an Excel summary from PDF or Excel test records.', icon: 'force', action: 'folder' },
  rise: { title: 'Temperature rise & derating', description: 'Plot both curves from imported or entered test data.', icon: 'curve', action: 'open', keywords: ['T-rise'] },
  equipment: { title: 'Update equipment list', description: 'Update an internal report copy using EquipmentID.docx or typed equipment IDs.', icon: 'reports', action: 'report' },
  header: { title: 'Edit report header', description: 'Edit a Word report’s header and save a separate copy.', icon: 'edit', action: 'report' },
  customer: { title: 'Generate customer report', description: 'Convert an internal Word report into a customer report.', icon: 'file-export', action: 'report' },
  encrypt: { title: 'Encrypt a copy', description: 'Save encrypted Word, Excel or PowerPoint copies beside the originals.', icon: 'lock', action: 'encrypt' },
} satisfies Record<string, Entry>;

function ToolIcon({ name }: { name: Entry['icon'] }) {
  if (name !== 'force' && name !== 'curve') return <UiIcon name={name} />;
  return <svg className="ui-icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path d={name === 'force' ? 'M12 9V2m-3 3 3-3 3 3M12 15v7m-3-3 3 3 3-3M5 9h14v6H5zM8 12h8'
      : 'M3 3v16q0 2 2 2h16M7 16q3-10 6-5t7-6'} />
  </svg>;
}

export function ToolLabel({ id, mode, busy }: { id: keyof typeof catalog; mode?: 'folder' | 'file'; busy?: boolean }) {
  const { title, description, icon, action } = catalog[id];
  const folder = mode === 'folder' || action === 'folder';
  return <>
    <span className="tool-symbol"><ToolIcon name={icon} /></span>
    <strong>{title}</strong>
    <span className="tool-description">{description}</span>
    <span className={'tool-cue ' + action}>{action === 'open' ? <>Open workspace <UiIcon name="arrow-right" /></> :
      <><UiIcon name={folder ? 'folder' : 'file'} />{busy ? 'Working…' : folder ? 'Choose folder…' : mode ? 'Choose file…' : 'Choose Word file…'}</>}</span>
  </>;
}

// Preserve the shared report button's disabled state and picker callback.
export function customerAction(button: ReactNode) {
  return isValidElement<{ className: string; 'aria-label'?: string }>(button)
    ? cloneElement(button, { className: 'tool-row', 'aria-label': catalog.customer.title }, <ToolLabel id="customer" />)
    : button;
}

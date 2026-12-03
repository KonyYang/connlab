import type { ChapterBlock, ChapterEdit, ReportHeaderField } from '../../api/reportChapters';

type Props = {
  blocks: ChapterBlock[];
  edits: Record<string, ChapterEdit>;
  onEdit: (id: string, change: Pick<ChapterEdit, 'text'>) => void;
};

export function WordHeaderFields({ blocks, edits, onEdit }: Props) {
  const fields = blocks.filter((block): block is ReportHeaderField => 'header_area' in block);
  if (!fields.length) return <p>This Word copy has no header text to display.</p>;

  const areas = { first: new Map<string, ReportHeaderField[]>(), continuation: new Map<string, ReportHeaderField[]>() };
  for (const field of fields) {
    const variants = areas[field.header_area];
    if (!variants.has(field.header_variant)) variants.set(field.header_variant, []);
    variants.get(field.header_variant)!.push(field);
  }

  function fieldControl(field: ReportHeaderField) {
    if (!field.editable) {
      const linkedText = field.linked_field_id && edits[field.linked_field_id]?.text;
      const displayed = linkedText !== undefined && field.linked_prefix !== undefined && field.linked_suffix !== undefined
        ? field.linked_prefix + linkedText + field.linked_suffix : field.text;
      return <div key={field.id} className="report-header-field">
        <span>{field.label}</span><p>{displayed || '—'}</p>
      </div>;
    }
    const value = edits[field.id]?.text ?? field.text;
    return <label key={field.id} className="report-header-field">
      <span>{field.label}</span>
      <textarea rows={Math.max(1, Math.min(4, value.split('\n').length))} value={value}
        onChange={event => onEdit(field.id, {text: event.target.value})} />
    </label>;
  }

  return <div className="report-header-areas">
    {(['first', 'continuation'] as const).map(area => {
      const variants = areas[area];
      if (!variants.size) return null;
      const heading = area === 'first' ? 'First-page header' : 'Continuation headers';
      return <section key={area} aria-label={heading}>
        <h3>{heading}</h3>
        {Array.from(variants, ([variant, rows]) => <div key={variant} className="report-header-variant">
          {variant && <h4>{variant}</h4>}
          <div className="report-header-grid">{rows.map(fieldControl)}</div>
        </div>)}
      </section>;
    })}
  </div>;
}

import { UiIcon } from '../../components/common/UiIcon';
import type { TableBlock } from './reportTables';

const reasons:Record<string,string>={
  revision:'Tracked changes. Review the revisions in Word before editing.',
  symbol:'Word symbol. Edit it in Word to preserve the original sign.',
  field:'Word field or link. Update it in Word.',
  merge:'Merged cell. Edit the first cell of the merged area in Word.',
  nested:'Nested table. Edit the inner table in Word.',
  script:'Special superscript or subscript. Edit the formatting in Word.',
  object:'Embedded object. Edit it in Word to preserve its layout.',
  break:'Page or section break. Edit the layout in Word.',
  hidden:'Hidden text. Review the original text in Word.',
  control:'Content control. Edit the control in Word.',
  structure:'Protected Word structure. Review the original in Word.',
};

export function protectionHint(code?:string|null) {
  return (code && reasons[code]) || reasons.structure;
}

export function ReadOnlyTable({block}:{block:TableBlock}) {
  if (block.editable) return null;
  const codes=new Set(block.protection?.flat().filter(Boolean));
  codes.delete('merge');
  const reason=codes.size===1 ? protectionHint([...codes][0]) :
    codes.has('revision') ? 'Tracked changes and protected content. Review the original table in Word.' :
    protectionHint();
  return <div className="rt-readonly"><UiIcon name="lock" /> Read-only table · {reason}</div>;
}

import type {EquipmentCandidate, EquipmentReview} from '../../api/reportAuthoring';
import type {PreviewChapter} from '../../api/reportPreview';

export type EquipmentRow = {
  key:string; id:string;
  values?:{source:'word'|'manual'|'catalog';fields:string[];catalog?:string;period?:string};
};

export function canonicalId(value:string):string|null {
  const match=/^(?:DG-)?([QL]-[0-9]{4})$/i.exec(value.normalize('NFKC').trim());
  return match?'DG-'+match[1].toUpperCase():null;
}
export const idOf=(value:string)=>canonicalId(value) ?? value.trim();

export function wordRow(cells:string[],index:number):EquipmentRow {
  return {key:'word-'+index,id:cells[2] ?? '',values:{source:'word',fields:cells.map(value=>value.trim())}};
}

// A retained row may change position. Never borrow values from its old position.
export function fieldsOf(row:EquipmentRow) {
  const id=idOf(row.id);
  const fields=row.values?.fields;
  return fields && fields.length===5 && idOf(fields[2])===id?fields:['','',id,'',''];
}

export function manualChange(row:EquipmentRow,column:number,value:string,startCycle=false):EquipmentRow {
  const fields=[...fieldsOf(row)];
  if(fields[column]===value) return row;
  // A new certificate cannot inherit one date from the previous cycle.
  if (startCycle && (column===3 || column===4)) fields[column===3?4:3]='';
  fields[column]=value;
  return {...row,values:{source:'manual',fields}};
}

export function adopt(row:EquipmentRow,item:EquipmentCandidate,review:EquipmentReview):EquipmentRow {
  return {...row,id:item.fields[2],values:{source:'catalog',fields:item.fields,catalog:review.catalog_sha256,period:review.period ?? ''}};
}

export function sameFields(row:EquipmentRow,item:EquipmentCandidate) {
  return fieldsOf(row).every((field,i)=>i===2 || field.trim()===item.fields[i]);
}

export function matchesReview(row:EquipmentRow,review:EquipmentReview) {
  return row.values?.source!=='catalog' ||
    (row.values.catalog===review.catalog_sha256 && row.values.period===(review.period ?? ''));
}

// Both active and parked Chapter 7 use this projection. Unaccepted options
// never enter the projection. An order change keeps each row's own evidence.
export function equipmentInput(revision:number,hash:string,rows:EquipmentRow[]):PreviewChapter {
  const selected=rows.filter(row=>row.id.trim() || row.key.startsWith('word-') || row.values);
  const ids=selected.map(row=>idOf(row.id));
  const keys=ids.map(id=>id.toUpperCase());
  const snapshots=selected.filter(row=>row.values?.source==='catalog');
  const first=snapshots[0]?.values;
  const stale=first && snapshots.some(row=>row.values?.catalog!==first.catalog || row.values?.period!==first.period);
  const invalid=keys.includes('') || new Set(keys).size!==ids.length;
  return {kind:'equipment',...(invalid?{state:'missing' as const}:stale?{state:'stale' as const}:{}),
    request:{expected_revision:revision,expected_sha256:hash,report_ids:ids,
      equipment_rows:selected.map((row,index)=>({
        id:ids[index],source:row.values?.source ?? 'manual',fields:fieldsOf(row).map(field=>field.trim()),
      })),
      ...(first?{catalog_sha256:first.catalog,catalog_period:first.period}:{}),
    }};
}

import { describe, expect, it } from 'vitest';
import type { PurposeHistory, WordingContext, WordingTemplate } from '../../api/reportWording';
import { choiceCaption, composePurpose, purposeChoices, purposeHighlights, purposeNeedsAmbientConfirmation, type Choice } from './purposeSearch';

const oldThermal = 'This report summarizes the temperature rise testing conducted on CPI 500 Connectors to evaluate the temperature rise at 60 °C elevated ambient temperature, in accordance with the customer’s special requirements.';
const pattern = 'This report summarizes the {{thermal_test}} conducted on {{product}} to evaluate the {{thermal_subject}} at an ambient temperature of {{ambient}}, in accordance with {{customer_basis}}.';
const source:PurposeHistory = {
  id:'internal',project:'DL-2026-11-001',edition:'Internal',revision:'A',
  location:'DL-2026-11-001 CPI 500 Connectors Temperature Rise Testing Report.docx',
  original:oldThermal,text:pattern,scenario:'temperature',warnings:[],
};
const choice:Choice = {
  id:source.id,name:source.project,chapter:1,scenario:'temperature',text:source.text,source,
};
const currentValues = {product:'CPI-450 Board and Cable Connector',test_item:'Qualification test',specification:'GS-12-2182 REV2',section:'9.7',ambient:'27.962 °C'};
const context:WordingContext = {origin:'system',values:currentValues,draft_values:currentValues,scenario:'section',templates:[]};

describe('Purpose search',()=>{
  it('ranks exact report numbers ahead of template matches and similarly numbered reports',()=>{
    const template:WordingTemplate = {id:'preferred',chapter:1,name:'11-001',text:'Wording',scenario:'section',preferred:true};
    const other = {...source,id:'other',project:'DL-2026-11-001A',location:'DL-2026-11-001A.docx'};
    const rows = purposeChoices({...context,templates:[template],selected_id:template.id},[other,source],'All','11-001');
    expect(rows[0].item.id).toBe(source.id);
  });

  it('prioritizes the current product and test and exposes real edition differences',()=>{
    const customer = {...source,id:'customer',edition:'Customer',location:'DL-2026-11-001-CR.docx',
      original:source.original.replace(', in accordance',' with airflow lower than 0.5m/s, in accordance')};
    const identical = {...customer,id:'copy',original:source.original};
    const otherProduct = {...source,id:'other',project:'DL-2026-11-099',scenario:'section',
      location:'DL-2026-11-099 CPI 5000 Temperature rise.docx',original:source.original.replace('CPI 500','CPI 5000')};
    const values={product:'CPI-500 Connector',test_item:'Temperature rise test'};
    const rows = purposeChoices({...context,values,draft_values:values},[otherProduct,source,customer,identical],'All','温升');
    expect(rows.map(row=>row.item.id)).toEqual(['internal','customer','other']);
    expect(rows[1].detail).toContain('Airflow < 0.5 m/s');
    expect(choiceCaption(rows[0].item)).toBe('Internal + Customer · Rev A');
    expect(choiceCaption(rows[1].item)).toBe('Customer · Rev A');
  });

  it('keeps ambient temperature and airflow attached to their own source labels',()=>{
    const original = 'The temperature rise was 48 °C at 60 °C elevated ambient temperature. Ram speed was 2 m/s and airflow was below 0.5 m/s.';
    const [row] = purposeChoices(context,[{...source,original}],'All','11-001');
    expect(row.detail).toBe('Elevated ambient 60 °C · Airflow < 0.5 m/s');
    const [uncertain] = purposeChoices(context,[{...source,original:'The temperature rise was 48 °C and ram speed was 2 m/s.'}],'All','11-001');
    expect(uncertain.detail).toBeUndefined();
  });

  it('highlights visible equivalents without modifying case, spacing or unrelated model numbers',()=>{
    const text = 'ＣＰＩ-500 and CPI 5000 · Temperature Rise';
    const parts = purposeHighlights(text,'CPI 500 温升');
    expect(parts.filter(p=>p.match).map(p=>p.text)).toEqual(['ＣＰＩ','500','CPI','Temperature Rise']);
    expect(parts.map(p=>p.text).join('')).toBe(text);
  });
});

describe('Purpose preview',()=>{
  it('reuses confirmed current product, measured ambient and scoped specification instead of old facts',()=>{
    const draft = composePurpose(choice,context,{});
    expect(draft.text).toEqual('This report summarizes the temperature rise testing conducted on CPI-450 Board and Cable Connector to evaluate the temperature rise at a measured ambient temperature of 27.962 °C, in accordance with Section 9.7 of AFCI product specification GS-12-2182 REV2.');
    expect(draft.parts.find(part=>part.value==='27.962 °C')?.source).toBe('Measured ambient temperature at peak · Section 6');
    expect(draft.pending).toBe(false);
  });

  it('keeps a prescribed temperature and disputed basis editable and never fills either from a different type of evidence',()=>{
    const item = {...choice,text:choice.text.replace('at an ambient temperature of','at no more than')};
    const draft = composePurpose(item,{...context,basis_review:true},{});
    expect(draft.text).toContain('at no more than [Enter specified ambient temperature]');
    expect(draft.text).toContain('[Enter customer requirements]');
    expect(draft.text).not.toMatch(/27\.962|GS-12-2182|60 °C/);
    expect(draft.notes[0]).toContain('Measured ambient temperature at peak · Section 6 · 27.962 °C');
    expect(draft.pending).toBe(true);
  });

  it('keeps a prescribed temperature open even when the saved template preview already contains a measurement',()=>{
    const template = {...choice,source:undefined,text:'Testing {{product}} at a prescribed ambient temperature of {{ambient}}.',
      rendered:'Testing CPI-450 Board and Cable Connector at a prescribed ambient temperature of 27.962 °C.'};
    const withSelection = {...context,templates:[template],selected_id:template.id};
    expect(purposeNeedsAmbientConfirmation(withSelection)).toBe(true);
    expect(purposeNeedsAmbientConfirmation({...withSelection,templates:[{...template,text:pattern}]})).toBe(false);
    expect(purposeNeedsAmbientConfirmation({...withSelection,templates:[{...template,
      text:'Maintain the chamber at an ambient temperature of {{ambient}}.'}]})).toBe(true);
    const draft = composePurpose(template,context,{});
    expect(draft.text).toContain('at a prescribed ambient temperature of [Enter specified ambient temperature]');
    expect(draft.text).not.toContain('27.962 °C');
    expect(draft.pending).toBe(true);
    expect(draft.notes[0]).toContain('Measured ambient temperature at peak · Section 6 · 27.962 °C');
  });

  it('links a manually entered thermal name to its subject and clears filled prompts',()=>{
    const customerDraft = {...context,draft_values:{product:'Current',customer_basis:'the customer’s special requirements'}};
    const draft = composePurpose(choice,customerDraft,{thermal_test:'Temperature rise testing',ambient:'58 °C'});
    expect(draft.text).toContain('to evaluate the Temperature rise at an ambient temperature of 58 °C');
    expect(draft.pending).toBe(false);
    expect(draft.parts.find(part=>part.key==='ambient')?.filled).toBe(true);
  });

  it('does not infer project facts from unsaved Basic Information or a search for historical thermal reports',()=>{
    const draft = composePurpose(choice,{...context,draft_values:undefined},{});
    expect(draft.text).toContain('[Enter product]');
    expect(draft.text).toContain('[Enter temperature rise test]');
    expect(draft.text).not.toMatch(/CPI|GS-12|60 °C|27\.962/);
  });
});

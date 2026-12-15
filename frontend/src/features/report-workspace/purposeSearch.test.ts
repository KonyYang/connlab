import { describe, expect, it } from 'vitest';
import type { WordingContext, WordingTemplate } from '../../api/reportWording';
import { composeWording, wordingChoices, purposeHighlights, purposeNeedsAmbientConfirmation, readablePurpose } from './purposeSearch';

const base = 'This report summarizes the {{test_item}} conducted on {{product}}';
const customer:WordingTemplate = {id:'customer',name:'Customer requirements only',chapter:1,scenario:'customer',
  text:base+' to assess conformance to the customer’s special requirements.'};
const qualified:WordingTemplate = {id:'qualification',name:'Qualification',chapter:1,scenario:'qualification',
  text:base+' to assess conformance to AFCI product specification {{specification}}.'};
const temperature:WordingTemplate = {id:'temperature',name:'Thermal test',chapter:1,scenario:'temperature',
  text:base+' at an ambient temperature of {{ambient}} in accordance with the customer’s special requirements.'};
const currentValues = {product:'CPI-450 Board and Cable Connector',test_item:'Qualification test',
  specification:'GS-12-2182 REV2',section:'9.7',ambient:'27.962 °C'};
const context:WordingContext = {origin:'system',values:currentValues,draft_values:currentValues,scenario:'customer',templates:[]};

describe('Purpose template search',()=>{
  it('lists only Purpose templates and places the selected and appropriate preferred templates first with an empty query',()=>{
    const best = {...customer,id:'preferred',preferred:true};
    const unrelated = {...qualified,uses:100,preferred:true};
    const saved = {...context,templates:[unrelated,best,customer,{...qualified,id:'conclusion',chapter:2}],selected_id:customer.id};
    expect(wordingChoices(saved,'',1).map(row=>row.item.id)).toEqual(['customer','preferred','qualification']);
    expect(wordingChoices({...saved,selected_id:undefined},'',1).map(row=>row.item.id)).toEqual(['preferred','customer','qualification']);
  });

  it('finds the template by a linked past report number and keeps the matching source visible',()=>{
    const seed = {...temperature,id:'linked',source_labels:['D:\\Reports\\DL-2026-11-001 CPI 500 Temperature Rise.docx']};
    const similar = {...temperature,id:'similar',source_labels:['DL-2026-11-001A.docx']};
    const saved = {...context,templates:[similar,customer,seed]};
    const first = wordingChoices(saved,'11-001',1)[0];
    expect(first.item.id).toBe('linked');
    expect(first.summary).toBe('DL-2026-11-001 CPI 500 Temperature Rise.docx');
    expect(wordingChoices(saved,'CPI 500 温升',1).map(row=>row.item.id)).toEqual(['linked']);
    expect(wordingChoices(saved,'11-999',1)).toEqual([]);
  });

  it('matches a template name, test scenario, confirmed rendered text, wording and field labels',()=>{
    const scoped = {...qualified,rendered:'Qualification test to GS-12-2182 REV2, on CPI-450.'};
    const saved = {...context,templates:[customer,scoped,temperature],selected_id:customer.id};
    expect(wordingChoices(saved,'Qualification',1)[0].item.id).toBe(qualified.id);
    expect(wordingChoices(saved,'GS-12-2182',1)[0].item.id).toBe(qualified.id);
    expect(wordingChoices(saved,'温升',1).map(row=>row.item.id)).toEqual([temperature.id]);
    expect(wordingChoices(saved,'ambient temperature',1).map(row=>row.item.id)).toEqual([temperature.id]);
    expect(wordingChoices(saved,'special requirements',1).map(row=>row.item.id)).toEqual([customer.id,temperature.id]);
  });

  it('highlights visible equivalents without modifying case, spacing or unrelated model numbers',()=>{
    const text = 'ＣＰＩ-500 and CPI 5000 · Temperature Rise';
    const parts = purposeHighlights(text,'CPI 500 温升');
    expect(parts.filter(p=>p.match).map(p=>p.text)).toEqual(['ＣＰＩ','500','CPI','Temperature Rise']);
    expect(parts.map(p=>p.text).join('')).toBe(text);
  });
});

describe('Purpose template preview',()=>{
  it('keeps fixed customer wording and marks confirmed test and product values with their source',()=>{
    const draft = composeWording(customer,context,{});
    expect(draft.text).toBe('This report summarizes the Qualification test conducted on CPI-450 Board and Cable Connector to assess conformance to the customer’s special requirements.');
    expect(draft.parts.filter(part=>part.filled)).toEqual([
      {label:'Test item',value:'Qualification test',filled:true,source:'Basic Information'},
      {label:'Product',value:'CPI-450 Board and Cable Connector',filled:true,source:'Basic Information'},
    ]);
    expect(draft.parts.some(part=>part.key && !part.filled)).toBe(false);
  });

  it('assembles each field from its trusted record even when a leftover draft rendering differs',()=>{
    const draft = composeWording({...qualified,draft:'Testing old product to GS-old.'},context,{});
    expect(draft.text).toContain('CPI-450 Board and Cable Connector');
    expect(draft.text).not.toMatch(/old product|GS-old/);
    expect(draft.parts.find(part=>part.label==='Specification')).toMatchObject({source:'Basic Information',value:'GS-12-2182 REV2'});
  });

  it('asks for conflicting basis and fills it only from the manually edited preview',()=>{
    const conflict = {...context,basis_review:true};
    const draft = composeWording(qualified,conflict,{});
    expect(draft.parts.find(part=>part.key==='specification')).toMatchObject({label:'Specification',value:'[Enter specification]'});
    expect(draft.text).toContain('CPI-450 Board and Cable Connector');
    expect(draft.text).not.toContain('GS-12-2182');
    expect(draft.parts.some(part=>part.key && !part.filled)).toBe(true);
    const manual = composeWording(qualified,conflict,{specification:'GS-12-9001 Rev A'});
    expect(manual.text).toContain('GS-12-9001 Rev A');
    expect(manual.parts.some(part=>part.key && !part.filled)).toBe(false);
    expect(conflict.values.specification).toBe('GS-12-2182 REV2');
  });

  it('uses the applied measured temperature for a neutral measurement and identifies its Section 6 source',()=>{
    const draft = composeWording(temperature,context,{});
    expect(draft.text).toContain('at a measured ambient temperature of 27.962 °C');
    expect(draft.parts.find(part=>part.label==='Ambient temperature')).toMatchObject({
      value:'27.962 °C',source:'Measured ambient temperature at peak · Section 6',
    });
    expect(draft.parts.some(part=>part.key && !part.filled)).toBe(false);
  });

  it('keeps prescribed temperature open even when an eligible render already contains a measurement',()=>{
    const template = {...temperature,text:'Testing {{product}} at a prescribed ambient temperature of {{ambient}}.',
      rendered:'Testing CPI-450 Board and Cable Connector at a prescribed ambient temperature of 27.962 °C.'};
    const selected = {...context,templates:[template],selected_id:template.id};
    expect(purposeNeedsAmbientConfirmation(selected)).toBe(true);
    expect(purposeNeedsAmbientConfirmation({...selected,templates:[temperature]})).toBe(false);
    expect(purposeNeedsAmbientConfirmation({...selected,templates:[{...template,
      text:'Maintain the chamber at an ambient temperature of {{ambient}}.'}]})).toBe(true);
    const draft = composeWording(template,selected,{});
    expect(draft.text).toContain('at a prescribed ambient temperature of [Enter specified ambient temperature]');
    expect(draft.text).not.toContain('27.962 °C');
    expect(draft.parts.some(part=>part.key && !part.filled)).toBe(true);
    expect(draft.notes[0]).toContain('Measured ambient temperature at peak · Section 6 · 27.962 °C');
  });

  it('leaves fields open when Basic Information has not been confirmed and keeps legacy draft fields readable',()=>{
    const draft = composeWording({...customer,rendered:'Contains CPI-450 from an earlier preview.'},{...context,draft_values:{}},{});
    expect(draft.text).toContain('[Enter test item] conducted on [Enter product]');
    expect(draft.text).not.toContain('CPI-450');
    expect(draft.parts.some(part=>part.key && !part.filled)).toBe(true);
    expect(readablePurpose('{{thermal_test}} under {{general_specification}}')).toBe('[Enter temperature rise test] under [Enter specification]');
  });
});

describe('Conclusions draft facts',()=>{
  const template={chapter:2,id:'rise',scenario:'post_treatment',name:'Temperature rise · Preconditioning',
    text:'After {{preconditioning}}, the rise was {{max_rise}} at {{current}} and {{ambient}} ambient.'};
  const draft_values={max_rise:'≤52.10 °C',current:'550 A',ambient:'27.962 °C',preconditioning:'salt spray'};
  const facts={...context,draft_values};

  it('retains measured peak precision and relation with the applied current and preconditioning',()=>{
    const draft=composeWording(template,facts,{});
    expect(draft.text).toBe('After salt spray, the rise was ≤52.10 °C at 550 A and 27.962 °C ambient.');
    expect(draft.parts.find(p=>p.value==='≤52.10 °C')).toMatchObject({filled:true,source:'Section 6'});
  });

  it('keeps punctuation beside an editable field without changing the replacement sentence',()=>{
    const sentence={...template,text:'After {{preconditioning}}, follow {{specification}}.'};
    const empty=composeWording(sentence,{...facts,draft_values:{}},{});
    expect(empty.parts.filter(p=>p.key).map(p=>p.punctuation)).toEqual([',','.']);
    expect(empty.text).toBe('After [Enter preconditioning], follow [Enter specification].');
    const typed=composeWording(sentence,{...facts,draft_values:{}},{preconditioning:'salt spray',specification:'GS-12-1234'});
    expect(typed.text).toBe('After salt spray, follow GS-12-1234.');
  });

  it('includes each unit once for automatic, typed or pasted readings, including existing unit suffixes',()=>{
    const sentence={...template,text:'At {{current}} A and {{ambient}} °C, rise was {{max_rise}} °C, airflow below {{airflow_limit}} m/s.'};
    const expected='At 550 A and 27.962 °C, rise was ≤52.10 °C, airflow below 0.50 m/s.';
    expect(composeWording(sentence,facts,{airflow_limit:'0.50 m/s'}).text).toBe(expected);
    expect(composeWording({...sentence,text:sentence.text.replaceAll('°C','℃')},facts,
      {airflow_limit:'0.50 m/s'}).text).toBe(expected);
    expect(composeWording(sentence,{...facts,draft_values:{}},{current:'550 A',ambient:'27.962',max_rise:'≤52.10',airflow_limit:'0.50'}).text).toBe(expected);
    expect(composeWording({...template,text:'At {{current}} with {{airflow_limit}}.'},{...facts,draft_values:{}},
      {current:'355.00',airflow_limit:'<0.40'}).text).toBe('At 355.00 A with <0.40 m/s.');
  });

  it.each(['specified','nominal','elevated'])('never substitutes a measured peak ambient into a %s condition',name=>{
    const draft=composeWording({...template,text:'At {{ambient}} '+name+' ambient temperature.'},facts,{});
    expect(draft.text).toBe('At [Enter specified ambient temperature] '+name+' ambient temperature.');
    expect(draft.notes).toContain('Measured ambient temperature at peak · Section 6 · 27.962 °C');
  });

  it('uses the library order even if a different template is selected, preferred and frequently used',()=>{
    const other={...template,id:'air',name:'Airflow',uses:100,preferred:true};
    const results=wordingChoices({...facts,templates:[qualified,template,other],selected_id:other.id},'',2);
    expect(results.map(row=>row.item.id)).toEqual(['rise','air']);
  });
});

it('keeps fields withheld for a single conclusion editable, even with a value elsewhere in the project',()=>{
  const item={chapter:2,id:'controlled',scenario:'custom',name:'Condition',
    text:'Measured at {{ambient}}.',draft:'Measured at {{ambient}}.'};
  const current={...context,scenario:'custom'};
  expect(composeWording(item,current,{}).text).toBe('Measured at [Enter ambient temperature].');
  expect(composeWording(item,current,{ambient:'60 °C'}).text).toBe('Measured at 60 °C.');
});

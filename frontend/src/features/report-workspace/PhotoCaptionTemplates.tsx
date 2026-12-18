import type { WorksheetGroup } from '../../api/resultsWorksheet';
import type { GallerySample } from '../../api/sampleGallery';

export type CaptionContext = {group?:WorksheetGroup; product?:string; samples:GallerySample[]};

function unique(values: (string | undefined)[]) {
  return [...new Set(values.map(value => value?.trim()).filter((value):value is string =>
    !!value && !/^(?:[-—]|N\/A|TBD|\[.*\]|.*\{\{.*)$/i.test(value)))];
}

function sampleCaptions({product,samples}:CaptionContext) {
  const names = unique([product,...samples.map(item=>item.description)]);
  // Expand a stated connector type only. An arbitrary product name gives no
  // basis for choosing between a plug, header and receptacle.
  const types = names.flatMap(name=>{
    if (/\brec\.?$/i.test(name)) return [name+' Receptacles'];
    if (/\bhdr\.?$/i.test(name)) return [name+' Headers'];
    return [];
  });
  return unique([...names,...types,'Test Samples']);
}

function inspectionName(test:string) {
  return /\bvisual (?:inspection|examination)\b|外观检查|目视检查/i.test(test)
    || /\b(?:inspection|examination) of (?:the )?product\b/i.test(test)
    || /^(?:(?:initial|final|product) )?(?:visual|inspection|examination)$/i.test(test);
}

function subjects(group:WorksheetGroup) {
  const names:string[] = [];
  let visual = false;
  for (const row of group.rows) {
    const test = row.test.trim().replace(/\s+/g,' ').replace(/(?:\s+test(?:ing|s)?)+$/i,'');
    if (row.category === 'Visual' || inspectionName(test)) {
      visual = true;
    } else if (!/^(?:test(?:ing|s)?|group\s+\S+)$/i.test(test)) {
      names.push(test);
    }
  }
  const tests = unique(names).map(test=>/\btest(?:ing|s)?\b/i.test(test) ? test : test+' Testing');
  return {visual,tests};
}

// Every option is the exact text to insert. A step selection alone says
// nothing about which test, sample or exception a photograph depicts.
function options(context:CaptionContext) {
  const choices = new Map<string,string[]>();
  const {group} = context;
  if (group) {
    const {tests,visual} = subjects(group);
    if (tests.length) {
      const label = /^group\s/i.test(group.label) ? group.label : 'Group ' + group.label;
      const scopes = tests.length > 1 ? [label+' Testing',...tests] : tests;
      choices.set('Setup', tests.map(test=>'Setup of '+test));
      choices.set('After test', scopes.map(scope=>'Visual Examination of Samples after '+scope));
      choices.set('Before test', scopes.map(scope=>'Visual Examination of Samples before '+scope));
      choices.set('During test', tests.map(test=>'Samples during '+test));
      choices.set('Exceptions', tests.map(test=>'Abnormality Observed during '+test));
    } else if (visual) {
      choices.set('Inspection', ['Visual Examination of Samples','Abnormality Observed on Samples']);
    }
  }
  choices.set('Samples', sampleCaptions(context));
  return choices;
}

export function PhotoCaptionTemplates({context,index,insert}:{
  context:CaptionContext; index:number; insert:(caption:string)=>void;
}) {
  return <select className="cl-select photo-caption-templates" aria-label={'Caption template for photo group '+(index+1)}
    value="" onChange={event=>insert(event.currentTarget.value)}>
    <option value="" disabled>Caption templates</option>
    {Array.from(options(context),([title,items])=><optgroup label={title} key={title}>
      {items.map(text=><option key={text} value={text}>{text}</option>)}
    </optgroup>)}
  </select>;
}

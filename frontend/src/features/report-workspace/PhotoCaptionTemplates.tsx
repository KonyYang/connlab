import type { WorksheetGroup } from '../../api/resultsWorksheet';
import type { GallerySample } from '../../api/sampleGallery';

export type CaptionContext = {group?:WorksheetGroup; product?:string; samples:GallerySample[]};

function unique(values: (string | undefined)[]) {
  return [...new Set(values.map(value => value?.trim()).filter((value):value is string =>
    !!value && !/^(?:[-—]|N\/A|TBD|\[.*\]|.*\{\{.*)$/i.test(value)))];
}

// Every option is the exact text to insert. A step selection alone says
// nothing about which test, sample or exception a photograph depicts.
function options({product,group,samples}:CaptionContext) {
  const choices = new Map<string,string[]>();
  const names = unique([product,...samples.map(item=>item.description)]);
  const formats = names.flatMap(name=>/\b(?:receptacles?|headers?|plugs?)$/i.test(name) ? [] :
    [name+' Receptacles',name+' Plugs',name+' Headers']);
  choices.set('Samples', unique([...names,...formats,'Test Samples']));
  if (!group) return choices;

  const label = /^group\s/i.test(group.label) ? group.label : 'Group ' + group.label;
  const tests = unique(group.rows.map(row=>row.test));
  const subjects = unique([...tests.map(test=>/\btesting$/i.test(test) ? test : test + ' Testing'),label+' Testing']);
  choices.set('Setup', subjects.map(subject=>'Setup of '+subject));
  choices.set('Before test', subjects.map(subject=>'Visual Examination of Samples before '+subject));
  choices.set('After test', subjects.map(subject=>'Visual Examination of Samples after '+subject));
  choices.set('During test', subjects.map(subject=>'Samples during '+subject));
  choices.set('Exceptions', subjects.map(subject=>'Abnormality Observed during '+subject));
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

import { useRef } from 'react';
import { WordingText } from './WordingText';
import { scenarioLabels, scenariosFor, variableLabels } from '../../api/reportWording';
import { WordingPreview } from './WordingPreview';

export type EditorProps = {
  chapter:number; draft:{name:string; text:string; scenario:string};
  change:(next:EditorProps['draft'])=>void; disabled:boolean;
};

export function WordingFields({chapter,draft,change,disabled}:EditorProps) {
  const selection = useRef<{start:number;end:number}|undefined>(undefined);
  function replace(start:number,end:number,inserted:string) {
    change({...draft,text:draft.text.slice(0,start)+inserted+draft.text.slice(end)});
    selection.current = undefined;
  }
  return <div className="wm-fields">
    <label>Name<input type="text" disabled={disabled} maxLength={200} value={draft.name}
      onChange={e=>change({...draft,name:e.target.value})}/></label>
    <label>Use conditions<select disabled={disabled} value={draft.scenario}
      onChange={e=>change({...draft,scenario:e.target.value})}>
      {scenariosFor(chapter).map(key=><option key={key} value={key}>{scenarioLabels[key]}</option>)}
    </select></label>
    <label>Reusable text<WordingText rows={4} disabled={disabled} maxLength={20000} text={draft.text}
      onSelect={e=>{selection.current={start:e.currentTarget.selectionStart,end:e.currentTarget.selectionEnd};}}
      onEdit={({start,end,inserted})=>replace(start,end,inserted)}/></label>
    <select aria-label="Insert template variable" value="" disabled={disabled} onChange={e=>{
      const range = selection.current;
      replace(range?.start ?? draft.text.length,range?.end ?? draft.text.length,'{{'+e.target.value+'}}');
    }}>
      <option value="" disabled>Insert variable…</option>
      {Object.entries(variableLabels).map(([key,value])=><option key={key} value={key}>{value}</option>)}
    </select>
    <WordingPreview text={draft.text} purposeFields={chapter===1}/>
  </div>;
}

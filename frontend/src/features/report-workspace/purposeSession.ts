import { createContext, useContext, useLayoutEffect, useRef, useState } from 'react';
import type { ReportAuthoringOutput } from '../../api/reportAuthoring';
import { runtimeSessionStorage } from '../../runtimeEnvironment';

// Only the current tab may resume a search or reuse an uncommitted replacement.
// A changed Word output must not inherit a prior file's variable values or Undo.
export function purposeSessionKey(project:string, output:ReportAuthoringOutput, revision:number, chapter:string) {
  return 'purpose-finder:'+JSON.stringify([project,output.base_source_id,output.output_id,
    output.artifact?.sha256,revision,chapter]);
}

type Fields = Record<string,unknown>;
type Session = {fields:Fields; store:(key:string,value:unknown)=>void; reset:()=>void};
export const PurposeSession = createContext<Session|undefined>(undefined);

export function usePurposeSession(key:string|undefined) {
  const [failed,setFailed] = useState(false);
  const [session] = useState<Session|undefined>(()=>{
    if (!key) return;
    let fields:Fields = {};
    try {
      const saved = JSON.parse(runtimeSessionStorage.getItem(key) ?? '{}');
      if (saved && typeof saved === 'object' && !Array.isArray(saved)) fields = saved;
    } catch { /* Fresh session when browser storage cannot be read. */ }
    return {
      fields,
      store(name,value) {
        fields[name] = value;
        try {
          const raw = JSON.stringify(fields);
          runtimeSessionStorage.setItem(key,raw);
          setFailed(runtimeSessionStorage.getItem(key) !== raw);
        } catch { setFailed(true); }
      },
      reset() {
        for (const name of Object.keys(fields)) delete fields[name];
        try { runtimeSessionStorage.removeItem(key); setFailed(false); }
        catch { setFailed(true); }
      },
    };
  });
  return {session,failed};
}

// Keep field state local. Retain only edited, serializable preview values,
// never a file handle, an in-flight request or permission to replace text.
export function usePurposeField<T>(name:string, initial:T|(()=>T)) {
  const session = useContext(PurposeSession);
  const state = useState<T>(session && Object.hasOwn(session.fields,name)
    ? session.fields[name] as T : initial);
  const [value] = state;
  const previous = useRef(value);
  useLayoutEffect(()=>{
    if (session && !Object.is(previous.current,value)) {
      previous.current=value;
      session.store(name,value);
    }
  },[value,session,name]);
  return state;
}

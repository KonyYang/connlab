import {useEffect, useEffectEvent} from 'react';

// Chapter autosaves may advance the report while an import is folded. Only
// re-read the selected evidence. Never adopt it or revive an earlier approval.
export function useImportRecheck<T>(key:string|undefined,read:()=>Promise<T>,accept:(value:T)=>void,
    failed:(message:string)=>void) {
  const request=useEffectEvent(read);
  const apply=useEffectEvent((wanted:string,value:T)=>{
    if (wanted===key) accept(value);
  });
  const reject=useEffectEvent((wanted:string,error:unknown)=>{
    if (wanted===key) failed(error instanceof Error?error.message:'Unable to verify the current report.');
  });
  useEffect(()=>{
    if (!key) return;
    let active=true;
    void request().then(value=>{if (active) apply(key,value);})
      .catch(error=>{if (active) reject(key,error);});
    return ()=>{active=false;};
  },[key]);
}

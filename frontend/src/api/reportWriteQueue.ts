import {getRuntimeEnvironment} from '../runtimeEnvironment';
import {requestJson} from './client';

// These requests share the project's non-blocking registry lock. Keep them
// ordered within one window, without delaying reads or replaying a failed POST.
const active=new Map<string,Promise<unknown>>();

export function reportWrite<T>(project:string,url:string,init:RequestInit):Promise<T> {
  const runtime=getRuntimeEnvironment();
  const scope=JSON.stringify([runtime?.environment,runtime?.instance_id,project]);
  const run=()=>{
    const current=getRuntimeEnvironment();
    if(current?.environment!==runtime?.environment || current?.instance_id!==runtime?.instance_id) {
      throw new Error('Data instance changed. Reopen the project before saving.');
    }
    return requestJson<T>(url,init);
  };
  const prior=active.get(scope);
  const next=prior?prior.then(run,run):run();
  active.set(scope,next);
  const release=()=>{if(active.get(scope)===next) active.delete(scope);};
  void next.then(release,release);
  return next;
}

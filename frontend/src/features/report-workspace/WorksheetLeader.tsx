import {useEffect, useRef, useState} from 'react';
import {ActionButton} from '../../components/common/Actions';
import {UiIcon} from '../../components/common/UiIcon';
import {refreshCurrentProfile, useCurrentProfile} from '../../currentUser';
import {AccountDialog} from '../local-identity/AccountDialog';

// Use the actual setting. The shell's presentation fallback cannot sign a row.
export function useWorksheetLeader(issue?:string) {
  const {profile,loaded,busy,error}=useCurrentProfile();
  const name=profile?.display_name?.trim() ?? '';
  const normalized=name.normalize('NFKC').toLowerCase().replace(/\s+/g,' ');
  const placeholder=/\b(?:t[\s._‐–—-]*b[\s._‐–—-]*[cd]|unknown|unconfirmed|to[\s_‐–—-]+be[\s_‐–—-]+(?:confirmed|determined|defined|decided|verified|tested|assigned)|awaiting (?:confirmation|results?)|not (?:yet )?(?:confirmed|available|performed|conducted|measured|recorded)|no (?:results?|data|observations? recorded))\b|待确认|待定|待测|未完成|未测试|未确认|_{2,}/u;
  const valid=!/^(?:lab user|n\/?a|none|null|未设置|匿名)$/.test(normalized) && Array.from(name).length<=80 && !placeholder.test(normalized) &&
    /\p{L}/u.test(name) && !/[\x00-\x1f\x7f\ud800-\udfff]/u.test(name);
  const [seen,remember]=useState(valid?name:'');
  useEffect(()=>{ if (!loaded) void refreshCurrentProfile(); },[loaded]);
  useEffect(()=>{ if (/project leader/i.test(issue ?? '')) void refreshCurrentProfile(); },[issue]);
  useEffect(()=>{ if (!seen && valid) remember(name); },[seen,valid,name]);
  const changed=!!seen && seen!==name;
  return {name,error,busy:busy || !loaded,valid,changed,review:()=>remember(name),
    signer:loaded && !busy && !error && valid && !changed ? name : ''};
}

export function WorksheetLeader({leader,locked}:{leader:ReturnType<typeof useWorksheetLeader>;locked:boolean}) {
  const [open,show]=useState(false);
  const focus=useRef<HTMLButtonElement>(null);
  if (leader.busy && !open) return <span>Checking Project Leader…</span>;
  if (leader.error && !open) return <ActionButton size="compact" icon="refresh" disabled={locked}
    onClick={()=>void refreshCurrentProfile()}>Reload Project Leader</ActionButton>;
  if (!leader.valid || open) return <>
    <ActionButton ref={focus} size="compact" icon="settings" disabled={locked}
      onClick={()=>show(true)}>Set Project Leader</ActionButton>
    {open && <AccountDialog returnFocus={focus.current} locked={locked} onClose={()=>show(false)}/>}
  </>;
  if (leader.changed) return <ActionButton size="compact" icon="user" disabled={locked}
    onClick={leader.review}>Use updated leader · {leader.name}</ActionButton>;
  return <span className="c6-leader"><UiIcon name="user"/>Project Leader · <strong>{leader.name}</strong></span>;
}

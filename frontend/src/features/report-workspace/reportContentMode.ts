import {createContext,useContext,type RefObject} from 'react';

// This changes only the labels of the comparison surface. The server supplies
// identities, content, and decisions, including for earlier Word-backed reports.
export const InternalReportMode=createContext(false);
export const ReadingPeerChapter=createContext(false);
export const DraftListener=createContext<RefObject<(() => void)|undefined>|null>(null);
export function useInternalReport() {
  return useContext(InternalReportMode);
}

// Only generated worksheet reason codes use this mapping. Never alter user wording.
export function scopeReason(reason:string,internal:boolean) {
  if (internal && reason==='Check Word') return 'Check report';
  if (internal && reason==='Word content') return 'Existing report content';
  return reason;
}

import { useRef, useState } from 'react';
import {
  conclusionTemplates, exportPurposeTemplates, importPurposeTemplates, previewPurposeTemplates, type PurposeImportPreview,
} from '../../api/reportWordingLibrary';
import { scenarioLabels } from '../../api/reportWording';
import { ActionBar, ActionButton } from '../../components/common/Actions';
import { downloadBlob } from './downloadBlob';
import { ReportDialog } from './ReportDialog';
import { WordingPreview } from './WordingPreview';

type Props = { chapter:1|2; projectId:string; disabled:boolean; refresh:()=>Promise<void> };
type Review = { file:File; preview:PurposeImportPreview };

function LibraryPreview({review}:{review:Review}) {
  const {new_templates:items,skipped,errors}=review.preview;
  return <div className="purpose-import-summary">
    <small>{review.file.name}</small>
    <strong>{items.length} new · {skipped} skipped{errors.length ? ' · '+errors.length+' invalid' : ''}</strong>
    {skipped>0 && <small>Existing and repeated templates stay unchanged.</small>}
    {!!errors.length && <details>
      <summary>Review invalid rows</summary>
      {errors.map(reason=><p key={reason}>{reason}</p>)}
    </details>}
    {!!items.length && <details>
      <summary>Review new templates</summary>
      {items.map((item,i)=><div key={i}>
        <strong>{item.name}</strong> · {scenarioLabels[item.scenario]}
        <WordingPreview text={item.text} purposeFields/>
      </div>)}
    </details>}
  </div>;
}

export function LibraryTransfer({chapter,projectId,disabled,refresh}:Props) {
  const label=chapter===1 ? 'Purpose' : 'Conclusions';
  const library=chapter===1
    ? {download:exportPurposeTemplates,preview:previewPurposeTemplates,upload:importPurposeTemplates}
    : conclusionTemplates;
  const input=useRef<HTMLInputElement>(null);
  const load=useRef<HTMLButtonElement>(null);
  const save=useRef<HTMLButtonElement>(null);
  const [busy,setBusy]=useState<'preview'|'import'|'export'>();
  const [review,setReview]=useState<Review>();
  const [failure,setFailure]=useState<{operation:'import'|'export';message:string}>();
  const count=review?.preview.new_templates.length ?? 0;
  const exporting=failure?.operation==='export';

  function close() {
    setReview(undefined);
    setFailure(undefined);
  }

  async function transfer(operation:'preview'|'import'|'export',file?:File) {
    setBusy(operation);
    setFailure(undefined);
    try {
      if (operation==='export') {
        const result=await library.download(projectId);
        downloadBlob(result.blob,result.fileName || 'ConnLab-'+label+'.json');
      } else if (operation==='preview' && file) {
        setReview({file,preview:await library.preview(projectId,file)});
      } else if (operation==='import' && review && count) {
        await library.upload(projectId,review.file,review.preview.token);
        await refresh();
        setReview(undefined);
      }
    } catch (cause) {
      setFailure({operation:operation==='export' ? 'export' : 'import',
        message:cause instanceof Error ? cause.message : 'Check the file and try again.'});
    } finally { setBusy(undefined); }
  }

  return <>
    <ActionBar label={'Share '+label+' templates'} className="purpose-transfer">
      <input type="file" hidden ref={input} aria-label={label+' template file'} accept=".json,application/json"
        onChange={event=>{
          const file=event.currentTarget.files?.[0];
          event.currentTarget.value='';
          if (file) void transfer('preview',file);
        }}/>
      <ActionButton size="compact" icon="tray-import" ref={load} aria-label={'Import '+label+' templates'}
        title={'Import '+label+' templates from a ConnLab JSON file'} aria-haspopup="dialog"
        disabled={disabled || !!busy} busy={busy==='preview'} onClick={()=>input.current?.click()}>
        <span>Import</span>
      </ActionButton>
      <ActionButton size="compact" icon="tray-export" ref={save} aria-label={'Export all '+label+' templates'}
        title={'Export all available '+label+' templates to a JSON file'} disabled={disabled || !!busy}
        busy={busy==='export'} onClick={()=>void transfer('export')}><span>Export all</span></ActionButton>
    </ActionBar>
    {(review || failure) && <ReportDialog title={(exporting ? 'Export ' : 'Import ')+label+' templates'}
      compact busy={!!busy} focusHeading={!!busy} returnFocusTarget={exporting ? save.current : load.current} onClose={close}>
      {review && <LibraryPreview review={review}/>}
      {failure && <p role="alert">{failure.message}</p>}
      <ActionBar label="Template file actions" className="report-workspace-action-row">
        <ActionButton disabled={!!busy} onClick={close}>{count ? 'Cancel' : 'Close'}</ActionButton>
        {count>0 && <ActionButton variant="primary" icon="tray-import" busy={busy==='import'}
          disabled={disabled} onClick={()=>void transfer('import')}>Import {count}</ActionButton>}
      </ActionBar>
    </ReportDialog>}
  </>;
}

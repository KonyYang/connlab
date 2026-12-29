import {useEffect, useState} from "react";
import {requestJson} from "../../api/client";
import {boundResourceUrl} from "../../api/runtime";

type SourceReview = {
  source_name: string;
  transfer_time_hint: string | null;
  review_token: string | null;
};

export function LegacyApplicationSourceRecovery({projectId, disabled}: {projectId: string; disabled: boolean}) {
  const [open, setOpen] = useState(false);
  const path = `/api/projects/${encodeURIComponent(projectId)}/project-folder/application-form/legacy-source`;
  return (
    <details className="legacy-application-source" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>Recover a legacy Application Form</summary>
      {open && <RecoveryContents key={path} path={path} disabled={disabled} />}
    </details>
  );
}

function RecoveryContents({path, disabled}: {path: string; disabled: boolean}) {
  const [review, setReview] = useState<SourceReview>();
  const [loadError, setLoadError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const timingPath = `${path}/timing-hint`;

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    void requestJson<SourceReview>(timingPath, {signal: controller.signal}).then(value => {
      if (active) setReview(value);
    }).catch((error: unknown) => {
      if (active) setLoadError(error instanceof Error ? error.message : "Could not check the legacy source.");
    });
    return () => {
      active = false;
      controller.abort();
    };
  }, [timingPath]);

  async function saveHint() {
    if (!review?.review_token || !review.transfer_time_hint || saving || disabled || saved) return;
    setSaving(true);
    setSaveError("");
    try {
      await requestJson(timingPath, {method: "POST", body: JSON.stringify({review_token: review.review_token})});
      setSaved(true);
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : "Could not save the timing hint.");
    } finally {
      setSaving(false);
    }
  }

  if (loadError) return <p role="alert">{loadError}</p>;
  if (!review) return <p role="status">Checking the legacy source…</p>;
  return <>
    <p><a href={boundResourceUrl(path)} download={review.source_name}>Download {review.source_name}</a></p>
    <p>Check this historical copy before using it. It may predate manual edits to the project file.</p>
    {review.transfer_time_hint && <div>
      <p>Transfer time · {review.transfer_time_hint}</p>
      {saved ? <p role="status">Timing hint saved for review in Report.</p> :
        <button className="secondary-action" type="button" disabled={disabled || saving} onClick={() => void saveHint()}>
          Save timing hint
        </button>}
      {saveError && <p role="alert">{saveError}</p>}
    </div>}
  </>;
}

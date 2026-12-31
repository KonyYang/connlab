import { useLayoutEffect, useRef } from "react";
import { ApiRequestError, type MatrixEditorSessionConfirmRequest } from "../../api/client";
import { ActionBar, ActionButton } from "../../components/common/Actions";
import "./matrixReview.css";

export type ConditionAction = NonNullable<MatrixEditorSessionConfirmRequest["condition_action"]>;
export type ConditionChange = { message: string; steps: string[]; change_token: string };

export function readConditionChange(error: unknown): ConditionChange | null {
  if (!(error instanceof ApiRequestError) || error.status !== 409) return null;
  const detail = error.detail as Partial<ConditionChange> & { code?: unknown } | null;
  if (detail?.code !== "matrix_condition_change") return null;
  const { message, steps, change_token } = detail;
  if (typeof message !== "string" || !message.trim() ||
      typeof change_token !== "string" || !change_token.trim() ||
      !Array.isArray(steps) || !steps.length || !steps.every(step => typeof step === "string" && step.trim())) {
    return null;
  }
  return { message, steps, change_token };
}

type Props = {
  change: ConditionChange;
  cancel: () => void;
  confirm: (action: ConditionAction) => void;
  disabled: boolean;
};

export function MatrixConditionDecision({ change, cancel, confirm, disabled }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current!;
    if (element.showModal) element.showModal();
    else element.setAttribute("open", "");
    return () => element.close?.();
  }, []);
  return (
    <dialog ref={dialog} className="mx-review mx-condition" aria-labelledby="mx-condition-title" onCancel={cancel}>
      <header>
        <h2 id="mx-condition-title">Which condition did you test?</h2>
        <p>{change.message}</p>
      </header>
      <div className="mx-review-body">
        <ul>{change.steps.map((step, index) => <li key={index}>{step}</li>)}</ul>
        <p><strong>Correct original entry</strong> if you tested under the new condition. Results are kept. Recheck any execution details and mark them Done again.</p>
        <p><strong>New test required</strong> if the condition has changed. Keep the original records and mark these steps as pending.</p>
      </div>
      <ActionBar label="Test condition decision">
        <ActionButton variant="quiet" onClick={cancel}>Keep editing</ActionButton>
        <ActionButton disabled={disabled} onClick={() => confirm("correct")}>Correct original entry</ActionButton>
        <ActionButton disabled={disabled} onClick={() => confirm("retest")}>New test required</ActionButton>
      </ActionBar>
    </dialog>
  );
}

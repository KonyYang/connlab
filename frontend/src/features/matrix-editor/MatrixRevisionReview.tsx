import { useEffect, useRef } from "react";
import type { MatrixImpact } from "../../api/matrixDefinition";
import { ActionBar, ActionButton } from "../../components/common/Actions";

type Props = { impact: MatrixImpact; cancel: () => void; confirm: () => void; disabled: boolean };

export function MatrixRevisionReview({ impact, cancel, confirm, disabled }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    if (element.showModal) element.showModal();
    else element.setAttribute("open", "");
    return () => element.close?.();
  }, []);
  return (
    <dialog ref={dialog} className="mx-review" aria-labelledby="mx-review-title" onCancel={cancel}>
      <header>
        <h2 id="mx-review-title">Review Matrix revision</h2>
        <p>Compared with v{impact.active_confirmed_revision} · {impact.before_steps} → {impact.after_steps} steps</p>
      </header>
      <div className="mx-review-body" tabIndex={0}>
        <p>Previous documents and results stay with their version. Links reflect registered data only. Files have not been inspected.</p>
        {impact.warnings.map((warning, i) => <p key={i} className="mx-warning">{warning}</p>)}
        <dl className="mx-output">
          {impact.inventory.map(({ label, detail }, i) => <div key={i}><dt>{label}</dt><dd>{detail}</dd></div>)}
        </dl>
        {impact.changes.length > 0 && <table>
          <thead><tr><th>Group / Step</th><th>Change</th><th>Confirmed</th><th>Draft</th></tr></thead>
          {impact.changes.map(({ group, step, test_item, fields, links }, index) => (
            <tbody key={index}>
              {fields.map(({kind, before, after}, i) => (
                <tr key={i}>
                  {i === 0 && <th rowSpan={fields.length} scope="rowgroup">
                    {[group, step].filter(Boolean).join(" · ")}<div>{test_item}</div>
                  </th>}
                  <td>{kind}</td><td>{before || "—"}</td><td>{after || "—"}</td>
                </tr>
              ))}
              {links.length > 0 && <tr><td className="mx-links" colSpan={4}>{links.join(" · ")}</td></tr>}
            </tbody>
          ))}
        </table>}
      </div>
      <ActionBar label="Revision decision">
        <ActionButton icon="arrow-left" onClick={cancel}>Back to editing</ActionButton>
        <ActionButton variant="primary" icon="save" onClick={confirm} disabled={disabled}>Confirm revision</ActionButton>
      </ActionBar>
    </dialog>
  );
}

import type {ProjectRegistryRow} from "../../api/client";
import {groupLabels} from "../project-workbench/matrixProgress";
import "./registryProgress.css";

export function RegistryProgress({row}:{row:ProjectRegistryRow}) {
  const s=row.test_progress;
  const title=row.group_completion_details?.map(group=>{
    const state=group.status?groupLabels[group.status]:group.completed?"Completed":group.needs_review?"Review needed":"Not completed";
    return group.group_label+" · "+state+(group.historical?" · Historical":"");
  }).join("\n");
  return <td className="registry-status-text registry-status-cell" data-label="Group completion" title={title}>
    {s?<div className="registry-progress">
      <strong>{row.total_group_count?`${row.completed_group_count}/${row.total_group_count} groups`:"No applicable groups"}
        {!!s.historical && " · "+s.historical+" historical"}</strong>
      {!!s.na_groups && <span>{s.na_groups} N/A {s.na_groups===1?"group":"groups"}</span>}
      <span>{s.applicable?`${s.tested}/${s.applicable} tested`:s.total?"Not applicable":"Check Matrix"}</span>
      {!!s.verified_fail && <span className="registry-fail">{s.verified_fail} failed</span>}
      {!!s.reported_fail && <span className="registry-reported">{s.reported_fail} reported</span>}
      {!!(s.conflict || s.incomplete) && <span className="registry-reported">Check execution</span>}
      {(s.evidence_pending || !!s.review_required) && <span>Review required</span>}
    </div>:row.total_group_count == null ? (row.display_project_id_kind === "imported" ? "Matrix needed" : "—") :
      `${row.completed_group_count ?? 0} / ${row.total_group_count}`}
  </td>;
}

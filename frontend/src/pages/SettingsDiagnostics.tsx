import "./SettingsDiagnostics.css";
import {useState} from "react";
import {downloadSupportDiagnosticBundle, listProjects, type Project} from "../api/client";
import {cancelOfficeDiagnostics, runOfficeDiagnostics, type OfficeProgress} from "../api/officeDiagnostics";
import {ActionButton} from "../components/common/Actions";
import {UiIcon} from "../components/common/UiIcon";

const labels: Record<string, string> = {
  A1: "Blank document save", A2: "Received date", A3: "All Section 2 fields",
  A4: "Previous open options", A5: "Current form", A6: "Simplified open",
  A7: "Alternate folder", A8: "Quit before header update",
  P1: "Blank document PDF", P2: "Existing report", P3: "Saved inputs",
  P4: "Same document replay", P5: "Alternate PDF folder", P6: "Close before PDF verification"
};

const reasons: Record<string, string> = {
  alternate_not_selected_or_unavailable: "Alternate folder not selected or unavailable",
  select_form_copy: "No form selected", select_report_project: "No report project selected",
  current_report_required: "No current internal report",
  candidate_unavailable: "No candidate document", already_equal: "Values already match",
  exit_unconfirmed: "Content verified, Word exit unconfirmed",
  simple_open_not_verified: "Simplified write open unconfirmed. Use an unprotected form copy.",
  worker_timeout: "Timed out waiting for Word",
  word_still_busy: "Previous Word session still busy"
};

export function SettingsDiagnostics() {
  const [projects, setProjects] = useState<Project[]>();
  const [runId, setRunId] = useState("");
  const [stopping, setStopping] = useState(false);
  const [running, setRunning] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [message, setMessage] = useState("");
  const [alert, setAlert] = useState("");
  const [results, setResults] = useState<OfficeProgress[]>([]);
  const [identity, setIdentity] = useState<OfficeProgress["environment"]>();

  async function loadProjects() {
    if (projects) return;
    try {
      setProjects(await listProjects());
    } catch {
      setAlert("Could not load report projects. Reopen options to retry or run without a project.");
    }
  }

  async function cancel() {
    setStopping(true);
    try {
      await cancelOfficeDiagnostics(runId);
    } catch (error) {
      setAlert((error as Error).message);
      setStopping(false);
    }
  }

  async function run(form: HTMLFormElement) {
    if (running || exporting) return;
    const body = new FormData(form);
    if (!(body.get("form") as File)?.name) body.delete("form");
    if (!body.get("project_id")) body.delete("project_id");
    setRunning(true);
    setRunId("");
    setStopping(false);
    setResults([]);
    setAlert("");
    setMessage("Starting Office checks…");
    const completed: OfficeProgress[] = [];
    try {
      await runOfficeDiagnostics(body, item => {
        if (item.diagnostic_run_id) setRunId(item.diagnostic_run_id);
        if (item.environment) setIdentity(item.environment);
        if (item.case_id && item.status === "running") {
          setMessage(`${completed.length + 1}/${Object.keys(labels).length} · ${labels[item.case_id]}…`);
        } else if (item.case_id) {
          completed.push(item);
          setResults([...completed]);
        }
      });
      const passed = completed.filter(item => item.status === "passed").length;
      const failed = completed.filter(item => item.status === "failed").length;
      const other = ["skipped", "cancelled", "inconclusive"].map(status => {
        const count = completed.filter(item => item.status === status).length;
        return count ? count + " " + status : "";
      });
      setMessage([passed + " passed", failed + " failed", ...other].filter(Boolean).join(" · "));
      if (failed || completed.some(item => item.status === "inconclusive")) {
        setAlert("Review checks that need attention below and export diagnostics.");
      }
    } catch (error) {
      setMessage("");
      setAlert((error as Error).message);
    } finally {
      setRunning(false);
    }
  }

  async function download() {
    setExporting(true);
    setAlert("");
    try {
      const result = await downloadSupportDiagnosticBundle();
      const objectUrl = window.URL.createObjectURL(result.blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = result.fileName ?? "ConnLab_Diagnostics.zip";
      anchor.click();
      window.URL.revokeObjectURL(objectUrl);
      setMessage(result.incomplete ? "" : "Diagnostic package downloaded.");
      if (result.incomplete) setAlert("Partial download. Check summary.txt for missing logs or release details.");
    } catch (err) {
      setMessage("");
      setAlert(`Unable to export diagnostics: ${(err as Error).message}`);
    } finally {
      setExporting(false);
    }
  }

  return (
    <form className="setting-row office-diagnostics" onSubmit={e => {e.preventDefault(); void run(e.currentTarget);}}>
      <span className="setting-symbol"><UiIcon name="diagnostics" /></span>
      <strong className="setting-title">Diagnostics</strong>
      <div className="setting-value">
        <span>Export recent logs and Office results. Excludes project files, databases and settings.</span>
        {message && <strong className="setting-status" role="status">{message}</strong>}
        {alert && <span role="alert">{alert}</span>}
      </div>
      <div className="setting-actions">
        {running ? (
          <ActionButton key="cancel" size="compact" disabled={!runId || stopping} onClick={() => void cancel()}>
            {stopping ? "Finishing current check…" : "Cancel checks"}
          </ActionButton>
        ) : (
          <ActionButton key="run" size="compact" type="submit" disabled={exporting}>Run Office diagnostics</ActionButton>
        )}
        <ActionButton size="compact" icon="download" busy={exporting} disabled={running} onClick={() => void download()}>
          {exporting ? "Exporting…" : "Export diagnostics"}
        </ActionButton>
      </div>
      <div className="setting-form">
        <details onToggle={e => {if (e.currentTarget.open) void loadProjects();}}>
          <summary>Optional samples and folder comparison</summary>
          <div className="setting-form">
            <p>Use approved isolated copies only. Without samples, only blank document checks run. Word uses temporary files and never publishes them.</p>
            <div className="setting-field">
              <label htmlFor="office-form">E-3718 copy</label>
              <input id="office-form" name="form" type="file" accept=".docx" disabled={running} />
              <label htmlFor="office-project">Report project</label>
              <select id="office-project" name="project_id" disabled={running}>
                <option value="">No project</option>
                {projects?.map(p => <option key={p.project_id} value={p.project_id}>
                  {p.project_no || p.display_project_id || p.project_id}
                </option>)}
              </select>
            </div>
            <label><input type="checkbox" name="use_alternate" value="true" disabled={running} /> I can also use my Windows local Temp folder for these copies.</label>
          </div>
        </details>
        {identity && <span className="setting-status">Backend PID {identity.pid} · {identity.git_commit?.slice(0,12) || (identity.frozen ? "Unknown build" : "Development")}
          {identity.frozen && (identity.manifest_match ? " · EXE verified" : " · EXE identity unverified")}</span>}
        {results.length > 0 && <details className="office-results">
          <summary>Check results ({results.length})</summary>
          <div className="office-result-list">
          {results.map(r => <div key={r.case_id} className={r.status === "failed" ? "setting-warning" : "setting-value"}>
            <span>{r.case_id} · {labels[r.case_id!]}</span><strong>{r.status}</strong><span>{r.first_failure && (reasons[r.first_failure] || r.first_failure)} {r.reason && (reasons[r.reason] || r.reason)}
            {r.process_cleanup === "unconfirmed" && r.reason !== "exit_unconfirmed" && " · Word exit unconfirmed"}
            </span>
          </div>)}
          </div>
        </details>}
      </div>
    </form>
  );
}

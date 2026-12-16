import {useState, type ReactElement} from "react";
import {CustomerReportDownload} from "../features/report-workspace/CustomerReportDownload";
import { EquipmentListTool } from "../features/tools/EquipmentListTool";
import { ToolsReportHeader } from "../features/tools/ToolsReportHeader";
import { MechanicalSummaryTool } from "../features/tools/MechanicalSummaryTool";
import { EncryptionTool } from "../features/tools/EncryptionTool";
import { catalog, ToolLabel, customerAction } from "../features/tools/ToolLabel";
import "../tools.css";
import { MatrixEditorWorkspace } from '../features/matrix-editor/MatrixEditorWorkspace';
import { ToolsFeeWorkspace } from '../features/tools/ToolsFeeWorkspace';
import { clearPlanningSession } from '../api/toolsPlanning';

export function ToolsPage({
  onOpenTemperatureRise = () => { window.location.assign('/tools/temperature-rise'); },
}: { onOpenTemperatureRise?: () => void } = {}): ReactElement {
  const [planning, setPlanning] = useState<'matrix' | 'fee' | null>(() => new URLSearchParams(window.location.search).has('planning') ? 'matrix' : null);
  const [planningKey,setPlanningKey] = useState(0);
  if (planning === 'matrix') return <MatrixEditorWorkspace key={planningKey} standalone projectId="" onBackToWorkbench={()=>setPlanning(null)} onEvaluateFees={()=>setPlanning('fee')} onNewPlanningMatrix={() => {
    if (window.confirm('Clear this Tools Matrix and its fee estimate? Download any files you want to retain first.')) {
      clearPlanningSession(); setPlanningKey(value=>value+1);
    }
  }} />;
  if (planning === 'fee') return <ToolsFeeWorkspace onBack={()=>setPlanning('matrix')} />;
  return <section className="tools-page" aria-label="Tools">
    <section><h2>Planning &amp; analysis</h2>
      <div className="tool-list">
        <button type="button" className="tool-row" aria-label={catalog.plan.title} onClick={()=>setPlanning('matrix')}><ToolLabel id="plan" /></button>
        <MechanicalSummaryTool />
        <button type="button" className="tool-row" aria-label={catalog.rise.title} onClick={onOpenTemperatureRise}><ToolLabel id="rise" /></button>
      </div>
    </section>
    <section><h2>Reports</h2>
      <div className="tool-list">
        <EquipmentListTool />
        <ToolsReportHeader />
        <article className="tools-action-group" aria-label="Internal Report → Customer Report">
          <CustomerReportDownload tools renderActions={customerAction} />
        </article>
      </div>
    </section>
    <section><h2>File protection</h2><div className="tool-list"><EncryptionTool /></div></section>
  </section>;
}

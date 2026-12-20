import { useId, useLayoutEffect, useRef, useState } from 'react';
import type { Coefficients, DeratingAnalysis, TemperatureAnalysis, WorkbookTable } from '../../api/temperature';
import { sourceScan } from './sourceScan';
import { formatCurrent } from './currentPrecision';
import { UiIcon } from '../../components/common/UiIcon';

type Point = { x: number; y: number };
type Trace = { name: string; color: string; points: Point[]; markers?: boolean; line?: boolean };
type FitNote = { formula: string; rSquared: string; color: string };
const FIT_NOTE_LEFT = 78;
export const MAX_COLOR = '#dc7021';
const AVG_COLOR = '#1f66d1';
const polynomial = (coef: Coefficients, x: number) => (coef.a * x + coef.b) * x + coef.c;
const equation = (coef: Coefficients) => `${coef.a.toFixed(6)} I² ${coef.b < 0 ? '−' : '+'} ${Math.abs(coef.b).toFixed(6)} I ${coef.c < 0 ? '−' : '+'} ${Math.abs(coef.c).toFixed(6)}`;

/** The SVG is a numeric XY plot of the current calculation, not decorative artwork. */
function XYChart({ title, xTitle, yTitle, traces, guide, xLimit, currentAxis, currentDecimals = 0, showTitle = true, fitNotes = [] }: {
  title: string; xTitle: string; yTitle: string; traces: Trace[]; xLimit?: number;
  currentAxis: 'x' | 'y'; currentDecimals?: number; showTitle?: boolean;
  guide?: { x: number; labels: { y: number; text: string; color: string }[] };
  fitNotes?: FitNote[];
}) {
  const all = traces.flatMap(trace => trace.points);
  const maxX = xLimit ?? Math.max(1, ...all.map(point => point.x)) * 1.06;
  const minY = Math.min(0, ...all.map(point => point.y));
  const maxY = Math.max(1, ...all.map(point => point.y)) * 1.12;
  const x = (value: number) => 66 + value / maxX * 454;
  const normalizeY = (value: number) => (value - minY) / (maxY - minY);
  const noteLines = fitNotes.flatMap((note, index) => [
    { text: note.formula, y: 59 + index * 36, color: note.color },
    { text: note.rSquared, y: 75 + index * 36, color: note.color },
  ]);
  const fitDescription = noteLines.map(line => line.text).join('. ');
  const noteGroup = useRef<SVGGElement>(null);
  const [noteBounds, setNoteBounds] = useState<{ right: number; bottom: number }[]>([]);
  useLayoutEffect(() => {
    if (!noteGroup.current?.getBBox) return;
    setNoteBounds(Array.from(noteGroup.current.querySelectorAll('text'), element => {
      const box = element.getBBox();
      return { right: box.x + box.width + 4, bottom: box.y + box.height + 4 };
    }));
  }, [fitDescription]);
  // Reserve space above the grid when high points enter the upper-left annotation area.
  const overlapsNotes = noteBounds.some(({ right, bottom }) =>
    all.some(point => x(point.x) <= right && 280 - normalizeY(point.y) * 240 <= bottom));
  const plotTop = overlapsNotes ? 126 : 40;
  const y = (value: number) => 280 - normalizeY(value) * (280 - plotTop);
  const description = traces.map(trace => trace.name).join(', ') + '. See the results table for exact values.';
  return <div className="temperature-chart">
    <svg viewBox="0 0 560 335" role="img" aria-label={title}
      aria-description={fitDescription ? description + ' ' + fitDescription : undefined}>
      <title>{title}</title><desc>{description}</desc>
      {showTitle && <text x="280" y="19" textAnchor="middle" className="chart-title">{title}</text>}
      {Array.from({ length: 6 }, (_, i) => {
        const tickX = maxX * i / 5, tickY = minY + (maxY - minY) * i / 5;
        return <g key={i}>
          <line x1={x(tickX)} x2={x(tickX)} y1={plotTop} y2="280" className="chart-grid" />
          <line x1="66" x2="520" y1={y(tickY)} y2={y(tickY)} className="chart-grid" />
          <text x={x(tickX)} y="299" textAnchor="middle">{currentAxis === 'x' ? formatCurrent(tickX, currentDecimals) : tickX.toFixed(0)}</text>
          <text x="56" y={y(tickY) + 4} textAnchor="end">{currentAxis === 'y' ? formatCurrent(tickY, currentDecimals) : tickY.toFixed(0)}</text>
        </g>;
      })}
      <line x1="66" y1={plotTop} x2="66" y2="280" className="chart-axis" />
      <line x1="66" y1="280" x2="520" y2="280" className="chart-axis" />
      {traces.map(trace => <g key={trace.name}>
        {trace.line && <polyline fill="none" stroke={trace.color} strokeWidth="2" points={trace.points.map(point => `${x(point.x)},${y(point.y)}`).join(' ')} />}
        {trace.markers && trace.points.map((point, i) => <circle key={i} cx={x(point.x)} cy={y(point.y)} r="4" fill={trace.color}><title>{`${trace.name}: ${currentAxis === 'x' ? formatCurrent(point.x, currentDecimals) : point.x.toFixed(3)}, ${currentAxis === 'y' ? formatCurrent(point.y, currentDecimals) : point.y.toFixed(3)}`}</title></circle>)}
      </g>)}
      {guide && <g><line x1={x(guide.x)} x2={x(guide.x)} y1={plotTop} y2="280" stroke="#647084" strokeDasharray="6 4" />
        {guide.labels.map((label, index) => <g key={`${label.color}-${index}`}><circle cx={x(guide.x)} cy={y(label.y)} r="5" fill={label.color} />
          <text x={x(guide.x) + (guide.x > maxX * .75 ? -10 : 10)} y={index === 0 ? Math.min(y(label.y), 260) - 8 : Math.min(y(label.y) + 32, 276)} textAnchor={guide.x > maxX * .75 ? 'end' : 'start'} fill={label.color}>{label.text}</text></g>)}
      </g>}
      {fitNotes.length > 0 && <g ref={noteGroup}>
        {noteLines.map(line => <text key={line.y} className="temperature-fit-note" x={FIT_NOTE_LEFT} y={line.y} fill={line.color}>{line.text}</text>)}
      </g>}
      <text x="293" y="326" textAnchor="middle">{xTitle}</text>
      <text transform={`translate(17,${(plotTop + 280) / 2}) rotate(-90)`} textAnchor="middle">{yTitle}</text>
    </svg>
  </div>;
}

export function RiseChart({ analysis, currentDecimals = 0 }: { analysis: TemperatureAnalysis; currentDecimals?: number }) {
  const min = Math.min(...analysis.points.map(point => point.current));
  const max = Math.max(...analysis.points.map(point => point.current));
  const fitPoints = (coef: Coefficients) => Array.from({ length: 101 }, (_, i) => {
    const current = min + (max - min) * i / 100;
    return { x: current, y: polynomial(coef, current) };
  });
  const traces: Trace[] = [
    { name: 'Max ΔT', color: MAX_COLOR, markers: true, points: analysis.points.map(point => ({ x: point.current, y: point.maximum })) },
    { name: 'Avg Of Max ΔT', color: AVG_COLOR, markers: true, points: analysis.points.map(point => ({ x: point.current, y: point.average })) },
    { name: 'Max Fit', color: MAX_COLOR, line: true, points: fitPoints(analysis.maximum_fit.fitted_coefficients) },
    { name: 'Avg Fit', color: AVG_COLOR, line: true, points: fitPoints(analysis.average_fit.fitted_coefficients) },
  ];
  return <XYChart title="Temperature Rise vs Current" showTitle={false} xTitle="Current (A)" yTitle="Temperature Rise (°C)"
    traces={traces} currentAxis="x" currentDecimals={currentDecimals}
    fitNotes={[
      { formula: `Max ΔT = ${equation(analysis.maximum_fit.coefficients)}`, rSquared: `R² = ${analysis.maximum_fit.r_squared.toFixed(6)}`, color: MAX_COLOR },
      { formula: `Avg Of Max ΔT = ${equation(analysis.average_fit.coefficients)}`, rSquared: `R² = ${analysis.average_fit.r_squared.toFixed(6)}`, color: AVG_COLOR },
    ]} />;
}

export function StageResults({ points = [], table, currentDecimals }: {
  points?: TemperatureAnalysis['points']; table: WorkbookTable | null; currentDecimals: number;
}) {
  const stageDialog = useRef<HTMLDialogElement>(null);
  const stageTitleId = useId();
  const hasResults = points.length > 0;
  return <>
    <button type="button" className="temperature-stage-results-button" aria-haspopup="dialog" disabled={!hasResults}
      onClick={() => stageDialog.current?.showModal()}><UiIcon name="chart-stages" />Stage Results</button>
    {hasResults && <dialog ref={stageDialog} className="temperature-stage-dialog" aria-labelledby={stageTitleId}>
      <header className="temperature-stage-dialog-header">
        <h2 id={stageTitleId}>Stage Results</h2>
        <button type="button" onClick={() => stageDialog.current?.close()}>Close</button>
      </header>
      <div className="temperature-table-scroll" role="region" aria-label="Stage results table" tabIndex={0}>
        <table>
          <thead><tr><th scope="col">Scan</th><th scope="col">Current (A)</th><th scope="col">Max ΔT (°C)</th><th scope="col">Avg Of Max ΔT (°C)</th></tr></thead>
          <tbody>{points.map((point, i) => <tr key={i}>
            <td>{point.source_row === null ? 'Origin' : sourceScan(table, point.source_row) ?? 'Unavailable'}</td>
            <td>{formatCurrent(point.current, currentDecimals)}</td>
            <td>{point.maximum.toFixed(3)}</td>
            <td>{point.average.toFixed(3)}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </dialog>}
  </>;
}

export function DeratingChart({ result, currentDecimals = 0 }: { result: DeratingAnalysis; currentDecimals?: number }) {
  return <XYChart title="Current vs Ambient Temperature" showTitle={false} xTitle="Ambient Temperature (°C)" yTitle="Current (A)" xLimit={result.max_temperature} currentAxis="y" currentDecimals={currentDecimals}
    traces={[{ name: 'Basic (100%)', color: '#be3030', line: true, points: result.points.map(point => ({ x: point.ambient, y: point.basic })) },
      { name: '80% Derating', color: MAX_COLOR, line: true, points: result.points.map(point => ({ x: point.ambient, y: point.derated })) }]}
    guide={{ x: result.annotation.ambient, labels: [{ y: result.annotation.basic, text: `${formatCurrent(result.annotation.basic, currentDecimals)} A`, color: '#be3030' },
      { y: result.annotation.derated, text: `${formatCurrent(result.annotation.derated, currentDecimals)} A`, color: MAX_COLOR }] }} />;
}

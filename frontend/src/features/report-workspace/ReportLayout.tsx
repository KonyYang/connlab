import {useState, type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {ActionBar, IconButton} from '../../components/common/Actions';
import {UiIcon} from '../../components/common/UiIcon';
import {PageBack} from '../../components/layout/PageBack';
import {useTopBarActionsRoot} from '../../components/layout/TopBarActionsContext';
import {runtimeLocalStorage} from '../../runtimeEnvironment';
import './reportContentEditor.css';
import './reportNavigation.css';

export function ReportHeader({identity, back, pending}: {identity:string; back:()=>void; pending?:boolean}) {
  const root=useTopBarActionsRoot();
  const bar=<ActionBar className="report-workspace-commandbar" label="Report Workspace actions">
    <span className="report-workspace-identity" title={identity}>{identity}</span>
    <PageBack to="Workspace" label="Back To Workspace" onBack={back} pending={pending}/>
  </ActionBar>;
  return root ? createPortal(bar,root) : <header className="report-workspace-header"><h1>Report</h1>{bar}</header>;
}

// Destinations while the actual Word outline is still unopened. Never use an
// array index to address a Word chapter or to select between duplicate headings.
export const reportDestinations = ['Header','Purpose','Conclusions','Sample description','Test description',
  'Test methods / requirements','Test results','Equipment','Revision record'].map((name,index)=>({
    name,id:String(index),number:index+'.',label:index+'. '+name,
  }));

type Option = {id:string; label:string; name:string; number?:string};
type Layout = {
  options:Option[]; activeId:string; title:string; disabled:boolean; choose:(value:string)=>void;
  tools?:ReactNode; extra?:ReactNode; currentTool?:string; children:ReactNode;
};

const pref='report-chapters-collapsed';
export function ReportLayout({options,activeId,title,disabled,choose,tools,extra,currentTool,children}:Layout) {
  const [collapsed,setCollapsed]=useState(()=>{
    try { return runtimeLocalStorage.getItem(pref)==='1'; } catch { return false; }
  });
  function toggle() {
    setCollapsed(!collapsed);
    try { runtimeLocalStorage.setItem(pref,collapsed?'0':'1'); } catch { /* Optional preference. */ }
  }
  return <div className="report-editor-columns" data-collapsed={collapsed}>
    <aside className="report-editor-sidebar">
      <nav className="report-editor-list" aria-label="Report sections">
        <div className="report-nav-title">
          <strong><UiIcon name="list"/>{title}</strong>
          <IconButton icon={collapsed?'arrow-right':'arrow-left'} label={collapsed?'Expand chapters':'Collapse chapters'}
            aria-expanded={!collapsed} onClick={toggle}/>
        </div>
        {options.map(item=><button type="button" key={item.id} disabled={disabled} aria-label={item.label}
          title={item.label} className={item.number?'report-numbered-chapter':undefined}
          aria-current={activeId===item.id?'true':undefined} onClick={()=>choose(item.id)}>
          {item.number && <span className="report-chapter-number">{item.number}</span>}
          <span>{item.name}</span>
        </button>)}
      </nav>
      <div className="report-editor-controls">
        <label className="report-editor-picker">Report section<select aria-label="Report section" value={activeId}
          disabled={disabled} onChange={e=>choose(e.target.value)}>
          <optgroup label="Report content">{options.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}</optgroup>
          {currentTool && <option hidden value={activeId}>{currentTool}</option>}
        </select></label>
        {tools}
      </div>
      {extra}
    </aside>
    {children}
  </div>;
}

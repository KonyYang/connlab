import {ReportStepTools,useStepTools} from './ReportStepTools';
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { requestJson } from "../../api/client";
import type { ReportAuthoringState } from "../../api/reportAuthoring";
import { StepForceImport } from "./StepForceImport";

vi.mock("../../api/client", () => ({ requestJson:vi.fn() }));
vi.mock("../../api/reportAuthoringBatch", () => ({ getReportCoverage:vi.fn().mockResolvedValue({rows:[]}) }));
afterEach(() => { vi.clearAllMocks(); vi.mocked(requestJson).mockReset(); });

it('preserves an excluded component after partial adoption without repeating a reviewed one or reusing its limits',async()=>{
  const steps=['2','3'].map(step_token=>({row_id:'s'+step_token,step_token,group_id:'g',group_label:'1',test_item:'Force'}));
  const state={project_id:'p',revision:1,context:{steps,dl_number:'DL',matrix_id:'m'},outputs:[],
    sources:[{role:'mechanical',source_id:'wb',file_name:'force.xlsx'}],results:[]} as unknown as ReportAuthoringState;
  const preview={source_id:'wb',preview_sha256:'x',components:steps.map((step,i)=>({
    key:'C'+step.step_token,stage:'Initial',direction:'mating',sheet_name:'Test',extreme:1,
    source_cell:'C'+step.step_token,unit:'N',missing:[],candidates:i?steps:[step],rows:[]}))};
  const next={...state,revision:2};
  const request=vi.mocked(requestJson);
  request.mockReset().mockResolvedValueOnce(preview).mockResolvedValueOnce(next).mockResolvedValueOnce(preview)
    .mockResolvedValueOnce({...next,revision:3});
  const pending=vi.fn(),changed=vi.fn();
  function Host({s}:{s:ReportAuthoringState}){
    const tools=useStepTools(pending);
    return <>
      <button onClick={()=>tools.open({projectId:'p',matrix:'m',group:'g',row:'s2',token:'2'})}>Open tools</button>
      <ReportStepTools state={s} tools={tools} disabled={false} addSource={vi.fn()}
        contents={{measurements:null,llcr:null,electrical:null,results:null,
          force:<StepForceImport projectId="p" state={s} onChanged={changed} disabled={false}/>}}/>
    </>;
  }
  const {rerender}=render(<Host s={state}/>);
  fireEvent.click(screen.getByText('Open tools'));
  fireEvent.click(screen.getByText('Other data tools'));
  const enter=(name:string,value:string)=>fireEvent.change(screen.getByLabelText(name),{target:{value}});
  const confirm=()=>fireEvent.click(screen.getByText('Confirm selected measurements'));
  enter('Retained force workbook','wb');
  fireEvent.click(screen.getByText('Read workbook'));
  await screen.findByLabelText('C2 limit');
  enter('C2 limit','5');
  enter('C3 Target step',JSON.stringify(['g','s3','3']));
  enter('C3 limit','17.42');
  enter('Project requirement source','Clause B');
  fireEvent.click(screen.getByLabelText('Include C3'));
  confirm();
  await waitFor(()=>expect(changed).toHaveBeenCalledWith(next));
  expect(JSON.parse(String(request.mock.calls[1][1]?.body)).selections.map((s:{key:string})=>s.key)).toEqual(['C2']);
  expect(pending).toHaveBeenLastCalledWith(true);
  rerender(<Host s={next}/>);
  fireEvent.click(screen.getByText('Minimize import'));
  fireEvent.click(screen.getByText('Resume import'));
  fireEvent.click(screen.getByText('Read workbook'));
  await waitFor(()=>expect(screen.getByText('Read workbook').closest('fieldset')?.disabled).toBe(false));
  expect(screen.getByLabelText('C3 limit')).toHaveProperty('value','17.42');
  expect(screen.getByLabelText('Include C3')).toHaveProperty('checked',false);
  expect(screen.getByText('Confirm selected measurements')).toHaveProperty('disabled',true);
  fireEvent.click(screen.getByLabelText('Include C3'));
  enter('C3 Target step',JSON.stringify(['g','s2','2']));
  expect(screen.getByLabelText('C3 limit')).toHaveProperty('value','');
  expect(screen.getByText(/17\.42/)).toBeTruthy();
  enter('C3 limit','7');
  enter('C3 requirement source','Clause C');
  confirm();
  await waitFor(()=>expect(changed).toHaveBeenCalledTimes(2));
  expect(JSON.parse(String(request.mock.calls[3][1]?.body)).selections)
    .toEqual([expect.objectContaining({key:'C3',limit:'7',basis:'Clause C',step_token:'2'})]);
  expect(pending).toHaveBeenLastCalledWith(false);
});

it.each([true,false])('keeps an explicit force result selection (%s) when another step is reviewed',async checked=>{
  const step={row_id:'s2',step_token:'2',group_id:'g',group_label:'1',test_item:'Force'};
  const old={...step,row_id:'s3',step_token:'3'};
  const result=(id:string,target:typeof step)=>({target,source_id:'wb',profile:{key:id},result_id:id,
    data:{force_component:'mating',display:id+' force',sheet_name:'Test',source_cell:'C2'}});
  const retained=result('old',old);
  const state={project_id:'p',revision:1,context:{steps:[step,old],dl_number:'DL',matrix_id:'m'},outputs:[],
    sources:[{role:'mechanical',source_id:'wb',file_name:'force.xlsx'}],results:[retained]} as unknown as ReportAuthoringState;
  const next={...state,revision:2,results:[retained,result('new',step)]} as unknown as ReportAuthoringState;
  const request=vi.mocked(requestJson);
  request.mockResolvedValueOnce({source_id:'wb',preview_sha256:'x',components:[
    {key:'new',stage:'Initial',direction:'mating',sheet_name:'Test',extreme:1,source_cell:'C2',
      unit:'N',missing:[],candidates:[step],rows:[]}]}).mockResolvedValueOnce(next);
  const onChanged=vi.fn();
  const show=(s:ReportAuthoringState)=><StepForceImport projectId="p" state={s} onChanged={onChanged} disabled={false}/>;
  const {rerender}=render(show(state));
  fireEvent.click(screen.getByLabelText(/old force/));
  if (!checked) fireEvent.click(screen.getByLabelText(/old force/));
  fireEvent.change(screen.getByLabelText('Retained force workbook'),{target:{value:'wb'}});
  fireEvent.click(screen.getByText('Read workbook'));
  fireEvent.change(await screen.findByLabelText('new limit'),{target:{value:'5'}});
  fireEvent.change(screen.getByLabelText('Project requirement source'),{target:{value:'Requirement 4.2'}});
  fireEvent.click(screen.getByText('Confirm selected measurements'));
  await waitFor(()=>expect(onChanged).toHaveBeenCalledWith(next));
  rerender(show(next));
  expect(screen.getByLabelText(/old force/)).toHaveProperty('checked',checked);
  expect(screen.getByLabelText(/new force/)).toHaveProperty('checked',false);
  expect(request).toHaveBeenCalledTimes(2);
});

it("keeps ambiguous steps unselected and sends the engineer's limit and target together", async () => {
  const steps = ["5","8"].map(step_token => ({group_id:"g",group_label:"3",row_id:"row",step_token,test_item:"Mating / Un-mating force"}));
  const state = {project_id:"p",revision:2,sources:[{source_id:"wb",role:"mechanical",file_name:"measurements.xlsx"}],
    context:{steps,dl_number:"DL",matrix_id:"m"},outputs:[],results:[],mappings:[],base_source_id:null} as ReportAuthoringState;
  const request = vi.mocked(requestJson);
  request.mockResolvedValueOnce({source_id:"wb",preview_sha256:"hash",components:[
    {key:"force!O4",stage:"Initial",group:"3",direction:"unmating",sheet_name:"force",extreme:"8.58",source_cell:"O8",
      unit:"kgf",missing:[],candidates:steps,rows:[{sample_id:"#4",value:"8.58",cell:"O8"}]}]});
  const onChanged = vi.fn();
  const pending=vi.fn();
  function Host(){
    const tools=useStepTools(pending);
    return <>
      <button onClick={()=>tools.open({projectId:'p',matrix:'m',group:'g',row:'row',token:'5'})}>Open tools</button>
      <ReportStepTools state={state} tools={tools} disabled={false} addSource={vi.fn()}
        contents={{measurements:null,llcr:<select aria-label="LLCR view"><option>A</option><option>B</option></select>,
          electrical:null,results:null,force:<StepForceImport projectId="p" state={state} onChanged={onChanged} disabled={false}/>}}/>
    </>;
  }
  render(<Host/>);
  fireEvent.click(screen.getByText('Open tools'));
  fireEvent.click(screen.getByText('Other data tools'));
  fireEvent.change(screen.getByLabelText('LLCR view'),{target:{value:'B'}});
  expect(pending).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Retained force workbook"), {target:{value:"wb"}});
  fireEvent.click(screen.getByText("Read workbook"));
  const target = await screen.findByLabelText("force!O4 Target step");
  expect((target as HTMLSelectElement).value).toBe("");
  fireEvent.change(target, {target:{value:JSON.stringify(["g","row","5"])}});
  fireEvent.change(screen.getByLabelText("force!O4 limit"), {target:{value:"8.6"}});
  fireEvent.change(screen.getByLabelText("Project requirement source"), {target:{value:"Project requirement 4.2"}});
  request.mockResolvedValueOnce({...state,revision:3});
  fireEvent.click(screen.getByText("Confirm selected measurements"));
  await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  expect(pending).toHaveBeenCalledWith(true);
  expect(pending).toHaveBeenLastCalledWith(false);
  expect(screen.queryByText('Cancel import')).toBeNull();
  expect(screen.getByText('Back to editing')).toBeTruthy();
  const [url, options] = request.mock.calls[1];
  expect(url).toContain("force-workbook/confirm");
  expect(JSON.parse(String(options?.body))).toMatchObject({expected_revision:2,source_id:"wb",preview_sha256:"hash",
    selections:[{key:"force!O4",group_id:"g",row_id:"row",step_token:"5",limit:"8.6",basis:"Project requirement 4.2",bounded:false,precision:1}]});
});

it("does not fall back to Mis-mating when the workbook has no matching step", async () => {
  const steps = [{group_id:"g",group_label:"3",row_id:"row",step_token:"1",test_item:"Mis-mating"}];
  const state = {project_id:"p",revision:2,sources:[{source_id:"wb",role:"mechanical",file_name:"force.xlsx"}],
    context:{steps,dl_number:"DL",matrix_id:"m"},outputs:[],results:[],mappings:[],base_source_id:null} as ReportAuthoringState;
  vi.mocked(requestJson).mockResolvedValueOnce({source_id:"wb",preview_sha256:"hash",components:[
    {key:"force!B4",group:"3",direction:"mating",stage:"Initial",sheet_name:"force",source_cell:"B4",
      extreme:"10",unit:"N",missing:[],candidates:[],rows:[]}]});
  render(<StepForceImport projectId="p" state={state} onChanged={vi.fn()} disabled={false}/>);
  fireEvent.change(screen.getByLabelText("Retained force workbook"), {target:{value:"wb"}});
  fireEvent.click(screen.getByText("Read workbook"));
  const include = await screen.findByLabelText("Include force!B4");
  expect(include).toMatchObject({disabled:true, checked:false});
  expect(screen.getByLabelText("force!B4 Target step")).toHaveProperty("disabled", true);
  expect(screen.queryByRole("option", {name:/Mis-mating/})).toBeNull();
  expect(screen.getByText(/No matching force step/)).toBeTruthy();
  expect(screen.getByText("Confirm selected measurements")).toHaveProperty("disabled", true);
});

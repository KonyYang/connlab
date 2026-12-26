import {cleanup,fireEvent,render,screen} from '@testing-library/react';
import {afterEach,expect,it,vi} from 'vitest';
import {findReportCandidates} from '../../api/reportAuthoring';
import {ReportCandidates} from './ReportCandidates';

vi.mock('../../api/reportAuthoring',()=>({findReportCandidates:vi.fn()}));
afterEach(cleanup);

it('distinguishes an unavailable project scan from a verified empty folder',async()=>{
  const empty={items:[],total:0,next_offset:null,warnings:[]};
  vi.mocked(findReportCandidates).mockResolvedValueOnce({...empty,warnings:['Check the project identity.']})
    .mockResolvedValueOnce(empty);
  render(<ReportCandidates projectId="P" scope="project" disabled={false} select={vi.fn()}/>);
  await screen.findByText('Check the project identity.');
  expect(screen.queryByText('No matching Word reports found in this project.')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Refresh project files'}));
  await screen.findByText('No matching Word reports found in this project.');
  expect(screen.queryByText('Check the project identity.')).toBeNull();
});

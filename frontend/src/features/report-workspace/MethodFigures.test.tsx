import { useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import type { MethodFigure } from '../../api/reportChapters';
import { MethodFigures } from './MethodFigures';

const original:MethodFigure[] = [{
  id:'24-word',caption:'Figure 3~7 Illustration of Thermocouples Location',editable:true,
  images:[0,0,1].map((row,i)=>({id:'photo-'+i,row,editable:true,preview:'data:image/png;base64,AAAA'})),
},{
  id:'27-word',caption:'Figure 8&9: Setup of Temperature Rise Testing',editable:false,
  images:[0,1].map((row,i)=>({id:'photo-'+(i+3),row,editable:false,preview:'data:image/png;base64,AAAA'})),
}];
const block={id:'table',kind:'table' as const,editable:true,rows:[],editable_cells:[],layout:[],figures:original};
const picture=new File(['drawing'],'setup.png',{type:'image/png'});

function show() {
  const change=vi.fn();
  function Harness() {
    const [figures,setFigures]=useState(original);
    return <MethodFigures block={block} figures={figures} onChange={value=>{change(value);setFigures(value);}}/>;
  }
  render(<Harness/>);
  return {change, last:()=>change.mock.lastCall?.[0] as MethodFigure[]};
}

it('keeps grouped method illustrations in Word order and protects the caption number and complex group',async()=>{
  const {last,change}=show();
  expect(screen.getAllByRole('figure')).toHaveLength(2);
  expect(screen.getAllByRole('img')).toHaveLength(5);
  expect(screen.getAllByRole('button',{name:/Figure options/})).toHaveLength(1);
  fireEvent.click(screen.getByRole('button',{name:/Figure options/}));
  expect(change).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('Shared figure caption'),{target:{value:'Probe locations'}});
  expect(last()[0].caption).toBe('Figure 3~7 Probe locations');
  fireEvent.click(screen.getByRole('button',{name:'Replace image 2'}));
  fireEvent.change(screen.getByLabelText('Method image files'),{target:{files:[picture]}});
  await waitFor(()=>expect(last()[0].images[1].content).toMatch(/^data:image\/png;base64,/));
  expect(last()[0].images[0]).toEqual(original[0].images[0]);
  expect(last()[1]).toEqual(original[1]);
});

it('adds one group with a shared caption and removes it only after confirmation',async()=>{
  const {last}=show();
  fireEvent.click(screen.getByRole('button',{name:'Add figure'}));
  fireEvent.change(screen.getByLabelText('Method image files'),{target:{files:[picture,picture,picture]}});
  await waitFor(()=>expect(last()).toHaveLength(3));
  expect(last()[2].images.map(i=>i.row)).toEqual([0,0,1]);
  fireEvent.change(screen.getByLabelText('Shared figure caption'),{target:{value:'Airflow setup'}});
  fireEvent.click(screen.getByRole('button',{name:'Remove figure'}));
  expect(last()[2].caption).toBe('Airflow setup');
  fireEvent.click(screen.getByRole('button',{name:'Cancel'}));
  expect(last()).toHaveLength(3);
  fireEvent.click(screen.getByRole('button',{name:'Remove figure'}));
  fireEvent.click(screen.getByRole('button',{name:'Remove figure'}));
  expect(last()).toEqual(original);
});

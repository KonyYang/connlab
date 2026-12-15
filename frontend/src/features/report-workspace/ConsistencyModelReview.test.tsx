import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { ConsistencyReview } from './ConsistencyReview';

it('shows both model locations without deciding which is correct and records the source with the reason',()=>{
  const open=vi.fn(), submit=vi.fn();
  const model={id:'product-model-ek',label:'Check the product model',chapter:2,
    current:'Conclusions · EK550',proposed:'Title · EK500 / Purpose · EK500 / Samples · EK500',blocking:false,reason:''};
  const view=render(<ConsistencyReview disabled={false} review={{sha256:'compare',items:[model]}}
    chapterLinks={new Map([[2,open]])} onSubmit={submit} onEditing={vi.fn()}/>);
  expect(screen.getByText('Elsewhere in Word')).toBeTruthy();
  expect(screen.queryByText('Expected')).toBeNull();
  expect(screen.getByText(/Title · EK500/)).toBeTruthy();
  fireEvent.click(screen.getByText('Open Chapter 2'));
  expect(open).toHaveBeenCalledOnce();
  const record=screen.getByText('Record consistency review');
  const check=screen.getByRole('checkbox');
  const source=screen.getByLabelText('Supporting source') as HTMLInputElement;
  for(const char of 'Request p. 2') fireEvent.change(source,{target:{value:source.value+char}});
  fireEvent.click(check);
  expect(record).toHaveProperty('disabled',true);
  fireEvent.change(screen.getByLabelText('Reason for the model difference'),{target:{value:'Both parts are tested as a pair.'}});
  expect(check).toHaveProperty('checked',false);
  fireEvent.click(check);
  fireEvent.click(record);
  const reason='Request p. 2 | Both parts are tested as a pair.';
  expect(submit).toHaveBeenCalledWith([{id:model.id,reason}]);
  view.unmount();
  render(<ConsistencyReview disabled={false} review={{sha256:'updated',items:[{...model,reason}]}}
    onSubmit={submit} onEditing={vi.fn()}/>);
  expect(screen.getByLabelText('Supporting source')).toHaveProperty('value','Request p. 2');
  expect(screen.getByLabelText('Reason for the model difference')).toHaveProperty('value','Both parts are tested as a pair.');
  expect(screen.getByText('Recorded for this comparison')).toBeTruthy();
});

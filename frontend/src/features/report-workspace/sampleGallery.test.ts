import { describe, expect, it } from 'vitest';
import {
  alignPhotoPlan, appendPhotoPlan, figureLabel, pendingPhotoPlan, type PhotoPlan,
} from '../../api/sampleGallery';

const local = new File(['image'], 'Top.png', {type:'image/png'});
const plan:PhotoPlan = {start:4,caption_ids:['block-2'],groups:[{
  layout:'first', caption:'Connector and boards', photos:[
    {slot_id:'left',caption:'Connector',sample_rows:[{row:1,part:'OLD'}]},
    {file:local,caption:'New detail',replaced_slot_id:'right',row_ids:['new','orig']},
    {source_id:'project',caption:'Project photo'},
  ],
}]};
const samples = [
  {id:'new',row:1,part:'Added'},
  {id:'orig',originalRow:1,row:2,part:'Updated'},
];

describe('Sample figure edits', () => {
  it('numbers single photos, pairs and shared ranges like Word', () => {
    expect([figureLabel(4,1),figureLabel(4,2),figureLabel(4,5)]).toEqual(['Figure 4','Figures 4&5','Figures 4~8']);
  });

  it('resolves links by row identity and sends only the actual upload and Word selections', () => {
    const body = new FormData();
    const payload = appendPhotoPlan(body, alignPhotoPlan(plan,samples));
    expect(JSON.parse(JSON.stringify(payload))).toEqual({groups:[{
      layout:'first',caption:'Connector and boards',photos:[
        {slot_id:'left',caption:'Connector',sample_rows:[{row:2,part:'Updated'}]},
        {file_index:0,caption:'New detail',replaced_slot_id:'right',sample_rows:[{row:1,part:'Added'},{row:2,part:'Updated'}]},
        {source_id:'project',caption:'Project photo'},
      ],
    }]});
    expect(body.getAll('files')).toEqual([local]);
    expect(plan.groups[0].photos[0].sample_rows).toEqual([{row:1,part:'OLD'}]);
  });

  it('never reassigns an image to another sample that took the same row', () => {
    expect(() => alignPhotoPlan(plan,[samples[0]])).toThrow(/Figure 4/);
    expect(() => alignPhotoPlan({groups:[{caption:'',layout:'auto',photos:[
      {slot_id:'A',caption:'',links_changed:true,sample_rows:[{row:1,part:'Old'}]},
    ]}]},samples)).toThrow(/Figure 1/);
  });

  it('keeps unsaved local replacements as missing until the user reselects them', () => {
    const pending = JSON.parse(JSON.stringify(pendingPhotoPlan(plan)));
    expect(pending.groups[0].photos[1]).toEqual({caption:'New detail',missing_file:'Top.png',replaced_slot_id:'right',row_ids:['new','orig']});
    expect(() => appendPhotoPlan(new FormData(), pending)).toThrow('Top.png');
    expect(appendPhotoPlan(new FormData(),{groups:[]})).toEqual({groups:[]});
  });
});

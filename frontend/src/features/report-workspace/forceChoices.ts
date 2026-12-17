import type {ForceChoice} from '../../api/measurementImport';

export const partLabels={peak_board:'Board peak / cable hold',peak_cable:'Cable peak / board hold'};
export const holdLabels={end:'FEnd section',end1:'FEnd section 1'};

export function forceInputs({magnitude=false,button='',sample_map={},part_assignment='',hold_field='',
  force_observation=''}:Partial<ForceChoice>={}):ForceChoice {
  return {magnitude,button,sample_map,part_assignment,hold_field,force_observation};
}

export function forceDeclarations(value:Partial<ForceChoice>) {
  return [
    value.magnitude && 'Withdrawal magnitude',
    value.button && 'Button '+value.button,
    value.part_assignment && partLabels[value.part_assignment],
    value.hold_field && holdLabels[value.hold_field],
    value.force_observation,
    ...Object.entries(value.sample_map ?? {}).map(([curve,sn])=>'Curve '+curve+' → '+sn),
  ].filter(Boolean).join(' · ');
}
